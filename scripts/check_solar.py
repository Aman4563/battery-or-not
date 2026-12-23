"""Compare the solar model with the Global Solar Atlas. Run by hand, after `batteryornot weather`.

The Atlas gives a long-term average, and the model runs on one year of weather, so a gap of several
percent is normal.
"""

import sys
from datetime import date

from batteryornot.cli import CACHE
from batteryornot.home import sun_year
from batteryornot.solar import read_power

ATLAS = {"kerala": 1569.9, "bihar": 1438.4, "maharashtra": 1592.8}
"""Units a year from 1 kW at the best tilt, read from globalsolaratlas.info on 2026-12-23."""
MOST = 0.10


def main() -> int:
    worst = 0.0
    for name, expected in ATLAS.items():
        place, hours = read_power((CACHE / f"{name}.json").read_bytes())
        made = sum(sun_year(place, hours, date(2020, 4, 1))[0]) / 1000
        gap = made / expected - 1
        worst = max(worst, abs(gap))
        print(f"{name:12} model {made:6.0f}  atlas {expected:6.0f}  {gap:+.1%}")
    return int(worst > MOST)


if __name__ == "__main__":
    sys.exit(main())
