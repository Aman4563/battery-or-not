"""A made-up home in Kerala under the disputed 2025 rules, summed up month by month from the documents.

It shares no code with the bill calculator. It says "equal" or "different", never an amount.
"""

from datetime import datetime, timedelta

from batteryornot.bill import Home
from batteryornot.home import Battery, HomeYear
from batteryornot.rules import CAR_LATER, DO_NOTHING, STORE_SUN
from batteryornot.tariff import load
from batteryornot.yearly import yearly

START = datetime(2026, 4, 1)
WHEN = [START + timedelta(hours=i) for i in range(365 * 24)]
SLABS = ((50, 335), (100, 425), (150, 535), (200, 720), (250, 850))
WHOLE = ((300, 675), (350, 760), (400, 795), (500, 825), (None, 920))
CAP, POWER = 6080, 3200


def half_up(top, bottom):
    return (2 * top + bottom) // (2 * bottom)


def sun_wh(at):
    if not 8 <= at.hour < 17:
        return 0
    return 1500 if at.month in (3, 4, 5, 6, 7, 8, 9) else 400


def flows(battery):
    """Taken and sent in each hour, for 400 W all day. The battery stores spare sun and serves at any hour."""
    store, out = 0, []
    for at in WHEN:
        net = 400 - sun_wh(at)
        moved = 0
        if battery and net < 0:
            moved = min(-net, POWER, (CAP - store) * 1000 // 950)
            store += moved * 950 // 1000
        elif battery and net > 0:
            given = min(net, POWER, store * 950 // 1000)
            store -= -(-given * 1000 // 950)
            moved = -given
        out.append((max(0, net + moved), max(0, -net - moved)))
    return out


def energy(wh):
    if wh > 250_000:
        rate = next(r for top, r in WHOLE if top is None or wh <= top * 1000)
        return half_up(wh * rate, 1000)
    total, low = 0, 0
    for top, rate in SLABS:
        high = min(wh, top * 1000)
        if high > low:
            total += half_up((high - low) * rate, 1000)
            low = high
    return total


def months(flow):
    """For each month: taken and sent in the solar hours 8 to 18, the peak 18 to 23:30 and the rest."""
    out = {}
    for at, (taken, sent) in zip(WHEN, flow):
        row = out.setdefault((at.year, at.month), {z: [0, 0] for z in ("solar", "peak", "off")})
        if at.hour == 23:  # half of this hour is still peak
            parts = (("peak", taken // 2, sent // 2), ("off", taken - taken // 2, sent - sent // 2))
        else:
            zone = "solar" if 8 <= at.hour < 18 else "peak" if 18 <= at.hour < 23 else "off"
            parts = ((zone, taken, sent),)
        for zone, a, b in parts:
            row[zone][0] += a
            row[zone][1] += b
    return out


def net_metering(flow, scaled, march):
    into = {"solar": 100, "peak": 133, "off": 117} if scaled else dict.fromkeys(("solar", "peak", "off"), 100)
    worth = {"solar": 100, "peak": 75, "off": 85} if scaled else dict.fromkeys(("solar", "peak", "off"), 100)
    bank = total = billed = 0
    for key, row in months(flow).items():
        need = {}
        for zone, (taken, sent) in row.items():
            need[zone] = max(0, taken - sent)
            bank += max(0, sent - taken) * into[zone] // 100
        for zone in ("solar", "off", "peak"):
            covers = bank * worth[zone] // 100
            if covers >= need[zone]:
                bank -= -(-need[zone] * 100 // worth[zone])
                need[zone] = 0
            else:
                need[zone] -= covers
                bank = 0
        units = sum(need.values())
        due = energy(units)
        due += half_up(due, 10) + 3 * 4700 + 600 + 1000 + 3000
        if bank:
            used = min(bank, -(-due * 1000 // 279))
            due -= min(due, half_up(used * 279, 1000))
            bank -= used
        last = key == (2027, 3)
        if not last or march:
            bank -= half_up(bank * 2, 100)
        total += due - (half_up(bank * 279, 1000) if last else 0)
        billed += units
    return total, billed


def net_billing(flow):
    total = billed = 0
    for row in months(flow).values():
        taken = sum(a for a, _ in row.values())
        due = energy(taken)
        due += half_up(due, 10) + 3 * 4700 + 600 + 1000 + 3000
        due -= half_up((row["solar"][1] + row["off"][1]) * 307, 1000)
        total += due - half_up(row["peak"][1] * 4605, 10_000)
        billed += taken
    return total, billed


def compare(name, found, mine):
    gap = abs(found.cost - mine[0]), abs(found.billed_wh - mine[1])
    word = "equal" if gap == (0, 0) else "within a rupee a year" if gap[0] <= 100 and gap[1] <= 24 else "different"
    print(f"{name}: {word}")


def main():
    tariff = load("kerala-lt1")
    for kw, scheme in ((2, "kerala-2025-net-metering"), (3, "kerala-2025-net-metering"), (2, "kerala-2025-net-billing")):
        year = HomeYear("x", START, 60, (400,) * len(WHEN), tuple(0 for _ in WHEN), (), (True,) * len(WHEN), ())
        # 1,500 and 400 W from the whole plant, whatever its size
        per_kw = tuple(-(-sun_wh(at) // kw) for at in WHEN)
        made = [w * kw for w in per_kw]
        assert all(m == sun_wh(at) for m, at in zip(made, WHEN)) or kw == 3
        if kw == 3:  # 400 is not a multiple of 3: take 1,500 and 402
            globals()["sun_wh"] = lambda at, old=dict(zip(WHEN, made)): old[at]
        year = HomeYear("x", START, 60, year.load, per_kw, (), year.grid, ())
        home = Home("single_phase", 3000, kw * 1000, scheme, fixed_per_kw=True)
        found = yearly(home, Battery(CAP, POWER), tariff, year, [DO_NOTHING, CAR_LATER, STORE_SUN])
        for one in found:
            if "2020" in one.reading:
                continue
            march = "March: taken" in one.reading
            for label, option, flow in (("none", one.without["do nothing"], flows(False)), ("battery", one.battery[0], flows(True))):
                mine = net_billing(flow) if "billing" in scheme else net_metering(flow, kw > 2, march)
                compare(f"{scheme}, plant {kw} kW, 2% in March {march}, {label}", option, mine)


if __name__ == "__main__":
    main()
