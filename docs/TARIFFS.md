# Tariffs

The rates live in [`src/batteryornot/tariffs`](../src/batteryornot/tariffs), one JSON file for each
tariff. Every rate names the document and page it was read on. All documents were read on
**2026-12-23**. `batteryornot tariffs` prints the list, any legal dispute, and what is left out.

| Tariff | Who | Dates | Main sources |
|---|---|---|---|
| `kerala-lt1` | Homes in Kerala, LT-I | 2025-04-01 to 2027-03-31 | [Schedule of tariff and terms and conditions for retail supply, Kerala Gazette No. 3939](https://dev.erckerala.org/api/storage/orders/vnp1XnN5z47r0dCh18rj3s2e1q2utii3T8AtwUMm.pdf); [Tariff order in OP No. 18/2023](https://dev.erckerala.org/api/storage/orders/DHbrNDrCvxmdGffDdSjHklbBvcbgp7RRxXEdQPSl.pdf) |
| `bihar-ds2` | Urban homes in Bihar with a smart meter, DS-II | 2026-04-01 to 2027-03-31 | [Retail tariff order for 2026-27](https://sbpdcl.co.in/Tariff_Regulation_PDF/388/K.%204420/TARIFF%20SCHEDULE.PDF); [Rooftop Solar Grid Interactive Systems Regulations, 2018](https://berc.co.in/images/pdf/Regulation/rooftop-solar-gazet.pdf) |
| `maharashtra-lt1b` | Homes supplied by MSEDCL, LT I (B) | 2026-04-01 to 2027-03-31 | [Order in Case No. 75 of 2025](https://www.mahadiscom.in/wp-content/uploads/2026/07/Tariff-Order_Case-No.-75-of-2025-dated-25th-March-2026.pdf); [Multi-year tariff order in Case No. 217 of 2024](https://www.mahadiscom.in/consumer/wp-content/uploads/2025/08/MSEDCL-MYT-Order_Case_no_217-of-2024.pdf); [Grid Interactive Rooftop Renewable Energy Generating Systems Regulations, 2019](https://merc.gov.in/wp-content/uploads/2022/07/Grid-Interactive-RRE-Regulations2019-English.pdf) |

## In dispute: Kerala's solar rules

Kerala published [Renewable Energy and Related Matters Regulations, 2025](https://dev.erckerala.org/api/storage/final-regulations/BDm5OZBLIuAbHoyTX0xoploDz82DbFy1O6klxxfS.pdf) in November 2025. Whether they apply is not settled, so the
file holds both sets of rules and marks each one as disputed.

- **In force.** The regulations say they apply from the day they were published (Regulation 1.3). A
  [solar guide](https://luminity.in/guides/kerala-rooftop-solar-subsidy/) updated on 22 October 2026 describes them as current.
- **Stayed.** [LiveLaw](https://www.livelaw.in/high-court/kerala-high-court/kerala-high-court-kserc-domestic-on-grid-power-prosumer-forum-kerala-corruption-kseb-309476) reported a one-month stay by the Kerala High
  Court on 10 November 2025. Another [guide](https://fgesolar.in/blog/govt/kseb-solar-application-timeline-feasibility) quotes an answer given in the
  Kerala Assembly on 27 October 2026, which says that the stay continues.

We read reports of the court order and of the Assembly answer, not the originals. If you have solar in
Kerala, ask your section office which rules it applies.

## Unclear: Bihar's solar rule

When a home with solar is on time-of-day prices, Bihar's 2018 rule nets each part of the day first.
Units left over count as if they were made in the off-peak hours (clause 8.1). It can be read two ways:

- Left-over units can only cancel off-peak use, so solar made at noon does not cancel use in the evening.
- Left-over units can cancel use at any hour, up to the home's total.

The difference is large, and it can decide whether a battery pays. Maharashtra's regulator noticed the
same problem in its own rule and settled it for homes: units can be used at any hour (order in Case No.
217 of 2024, paragraphs 7.13.74 to 7.13.80). We found no such decision in Bihar, so the file holds both
readings.

## Left out

A rate with no official page is left out, not estimated. These could change the answer:

- **Bihar's subsidy in 2026-27.** The first 125 units a month are free. The rate paid above that was
  found only for 2025-26.
- **Kerala's two-month bills.** The slabs are set per month. No official page was found that shows how
  a two-month reading is split.

Also left out: Bihar's electricity duty, Maharashtra's year-end payment for solar units in 2026-27,
Kerala's year-end payment under the 2020 rules, fuel surcharges, and rebates that depend on how a bill
is paid. Each file lists its own gaps with the reason.

## Checking

- `uv run python scripts/check_sources.py` downloads every document again and compares it with the
  SHA-256 of the file that was read. Web pages have no hash and can change without notice.
- The tests hold the rates typed a second time from the documents.
