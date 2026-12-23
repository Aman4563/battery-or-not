"""A thin layer over the HiGHS solver: columns, linear expressions and rows."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import highspy
import numpy as np

INF = highspy.kHighsInf


@dataclass(frozen=True)
class Lin:
    """A constant plus a weighted sum of columns."""

    terms: dict[int, float] = field(default_factory=dict)
    const: float = 0.0

    def __add__(self, other: Lin | float) -> Lin:
        if not isinstance(other, Lin):
            return Lin(self.terms, self.const + other)
        terms = dict(self.terms)
        for col, weight in other.terms.items():
            terms[col] = terms.get(col, 0.0) + weight
        return Lin(terms, self.const + other.const)

    __radd__ = __add__

    def __mul__(self, by: float) -> Lin:
        return Lin({col: weight * by for col, weight in self.terms.items()}, self.const * by)

    __rmul__ = __mul__

    def __neg__(self) -> Lin:
        return self * -1

    def __sub__(self, other: Lin | float) -> Lin:
        return self + (other * -1)


def total(parts: list[Lin]) -> Lin:
    """The sum of many expressions, without a copy for each one."""
    terms: dict[int, float] = {}
    const = 0.0
    for part in parts:
        const += part.const
        for col, weight in part.terms.items():
            terms[col] = terms.get(col, 0.0) + weight
    return Lin(terms, const)


@dataclass(frozen=True)
class Solution:
    values: list[float]
    cost: float
    """The cost of the plan that was found."""
    bound: float
    """No plan costs less than this. The solver has proven it."""
    complete: bool
    """Whether the solver finished, so that the two agree to within its tolerance."""
    prices: list[float]
    """What one more unit on the right-hand side of each row would cost. Empty with switches."""
    nodes: int
    """How many branches the solver looked at."""

    def __getitem__(self, what: Lin) -> float:
        return what.const + sum(self.values[col] * weight for col, weight in what.terms.items())


class NoPlan(Exception):
    """The solver found no plan at all."""


class Problem:
    def __init__(self) -> None:
        self.low: list[float] = []
        self.high: list[float] = []
        self.whole: list[bool] = []
        self.rows: list[tuple[float, float, dict[int, float]]] = []
        self.costs: list[Lin] = []

    def column(self, high: float = INF, low: float = 0.0, *, whole: bool = False) -> Lin:
        self.low.append(low)
        self.high.append(max(high, low))
        self.whole.append(whole)
        return Lin({len(self.low) - 1: 1.0})

    def switch(self) -> Lin:
        return self.column(1.0, whole=True)

    def most(self, what: Lin) -> float:
        """The largest value that the column limits allow."""
        return what.const + sum(
            weight * (self.high[col] if weight > 0 else self.low[col])
            for col, weight in what.terms.items()
            if weight
        )

    def least(self, what: Lin) -> float:
        return -self.most(-what)

    def equal(self, left: Lin, right: Lin | float) -> int:
        """Returns the number of the row."""
        self._row(left - right, 0.0, 0.0)
        return len(self.rows) - 1

    def at_most(self, left: Lin, right: Lin | float) -> None:
        self._row(left - right, -INF, 0.0)

    def zero_unless(self, what: Lin, on: Lin) -> None:
        """What must be zero when the switch is 0. What is never below zero."""
        most = self.most(what)
        if not math.isfinite(most):
            raise ValueError("this needs a column with a limit")
        if most > 0:
            self.at_most(what, on * most)

    def cost(self, what: Lin) -> None:
        self.costs.append(what)

    def _row(self, what: Lin, low: float, high: float) -> None:
        self.rows.append((low - what.const, high - what.const, what.terms))

    def fix(self, what: Lin, value: float) -> None:
        """Hold a single column at a value."""
        [col] = what.terms
        self.low[col] = self.high[col] = value

    def without_switches(self, found: Solution) -> None:
        """Hold every switch and whole number where a solution has it. What is left has prices."""
        for col, whole in enumerate(self.whole):
            if whole:
                self.low[col] = self.high[col] = round(found.values[col])
        self.whole = [False] * len(self.whole)

    def solve(self, *, nodes: int | None = None, gap: float = 1e-6) -> Solution:
        """Gap is in rupees. Nodes limits the search. A limit in seconds would make the answer
        depend on how fast, or how busy, the computer is.
        """
        cost = total(self.costs)
        model = highspy.HighsLp()
        model.num_col_, model.num_row_ = len(self.low), len(self.rows)
        weights = np.zeros(len(self.low))
        for col, weight in cost.terms.items():
            weights[col] = weight
        model.col_cost_, model.offset_ = weights, cost.const
        model.col_lower_, model.col_upper_ = np.array(self.low), np.array(self.high)
        model.row_lower_ = np.array([row[0] for row in self.rows])
        model.row_upper_ = np.array([row[1] for row in self.rows])
        model.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        starts = np.cumsum([0, *(len(row[2]) for row in self.rows)])
        model.a_matrix_.start_ = starts.astype(np.int32)
        model.a_matrix_.index_ = np.array([c for r in self.rows for c in r[2]], dtype=np.int32)
        model.a_matrix_.value_ = np.array(
            [w for r in self.rows for w in r[2].values()], dtype=float
        )
        if any(self.whole):
            kinds = highspy.HighsVarType
            model.integrality_ = [kinds.kInteger if w else kinds.kContinuous for w in self.whole]
        solver = highspy.Highs()  # type: ignore[no-untyped-call]
        solver.silent()
        if nodes is not None:
            solver.setOptionValue("mip_max_nodes", nodes)
        solver.setOptionValue("mip_rel_gap", 0.0)
        solver.setOptionValue("mip_abs_gap", gap)
        solver.setOptionValue("threads", 1)
        solver.setOptionValue("mip_feasibility_tolerance", 1e-7)
        solver.passModel(model)
        solver.run()
        info = solver.getInfo()
        complete = solver.getModelStatus() == highspy.HighsModelStatus.kOptimal
        if info.primal_solution_status != highspy.SolutionStatus.kSolutionStatusFeasible:
            raise NoPlan(solver.modelStatusToString(solver.getModelStatus()))
        found = info.objective_function_value
        proven = info.mip_dual_bound if any(self.whole) else (found if complete else -INF)
        solution = solver.getSolution()
        prices = [] if any(self.whole) else list(solution.row_dual)
        searched = max(int(info.mip_node_count), 0)
        return Solution(
            list(solution.col_value), found, min(proven, found), complete, prices, searched
        )
