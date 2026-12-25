# Tariffs

The rates live in [`src/batteryornot/tariffs`](../src/batteryornot/tariffs), one JSON file for each
tariff. Every rate names the document and page it was read on. All documents were read on
**2026-12-23**. `batteryornot tariffs` prints the list, any legal dispute, and what is left out.

This is not financial or legal advice. If a rate here differs from its source, the source is right.

| Tariff | Who | Dates | Main sources |
|---|---|---|---|
| `kerala-lt1` | Homes in Kerala, LT-I | 2025-04-01 to 2027-03-31 | [Schedule of tariff and terms and conditions for retail supply, Kerala Gazette No. 3939](https://dev.erckerala.org/api/storage/orders/vnp1XnN5z47r0dCh18rj3s2e1q2utii3T8AtwUMm.pdf); [Tariff order in OP No. 18/2023](https://dev.erckerala.org/api/storage/orders/DHbrNDrCvxmdGffDdSjHklbBvcbgp7RRxXEdQPSl.pdf); [Order in OP No. 43/2025 on fixed charges for homes with solar](https://dev.erckerala.org/api/storage/orders/LQfZOqyvp09jHL15ZT13MeuAHGAxNUy7SwJzsxf6.pdf) |
| `bihar-ds2` | Urban homes in Bihar with a smart meter, DS-II | 2026-04-01 to 2027-03-31 | [Retail tariff order for 2026-27](https://sbpdcl.co.in/Tariff_Regulation_PDF/388/K.%204420/TARIFF%20SCHEDULE.PDF); [Rooftop Solar Grid Interactive Systems Regulations, 2018](https://berc.co.in/images/pdf/Regulation/rooftop-solar-gazet.pdf) |
| `maharashtra-lt1b` | Homes supplied by MSEDCL, LT I (B) | 2026-04-01 to 2027-03-31 | [Order in Case No. 75 of 2025](https://www.mahadiscom.in/wp-content/uploads/2026/07/Tariff-Order_Case-No.-75-of-2025-dated-25th-March-2026.pdf); [Multi-year tariff order in Case No. 217 of 2024](https://www.mahadiscom.in/consumer/wp-content/uploads/2025/08/MSEDCL-MYT-Order_Case_no_217-of-2024.pdf); [Grid Interactive Rooftop Renewable Energy Generating Systems Regulations, 2019](https://merc.gov.in/wp-content/uploads/2022/07/Grid-Interactive-RRE-Regulations2019-English.pdf); [Order in Case No. 1/SM/2026 on generic tariffs for 2026-27](https://merc.gov.in/wp-content/uploads/2026/03/Order-in-Case-No.1-SM-2026.pdf) |

## In dispute: Kerala's solar rules

Which solar rules apply in Kerala is not settled. The file holds both sets and marks each as disputed.

- **The 2025 rules are in force, by their own text.** [They](https://dev.erckerala.org/api/storage/final-regulations/BDm5OZBLIuAbHoyTX0xoploDz82DbFy1O6klxxfS.pdf) say that they apply
  from the day they were published, with bills from 1 January 2026 (Regulation 1.3). A
  [solar guide](https://luminity.in/guides/kerala-rooftop-solar-subsidy/) updated on 22 October 2026 describes them as current.
- **The 2025 rules are stayed, and the 2020 rules have run out.** The High Court stayed the 2025 rules
  for one month on 10 November 2025 ([copy of the order](https://www.livelaw.in/pdf_upload/2157003979720254-630353.pdf), paragraph 6). On 27
  October 2026 the [minister told the Assembly](https://www.niyamasabha.org/codes/16kla/session_2/ans/u02372-271026-02-16.pdf) that the stay continues, and
  that the term of the [2020 rules](https://dev.erckerala.org/api/storage/final-regulations/E0cWWNYoa4k5QrVr5qliTZPepkm3JncnBp0za7eT.pdf) ended on 31 March 2025. The regulator had been
  asked which rules to use for 2025-26. It declined to say while the case is in court.

The court order was read in a copy on a news site, and the Assembly's answer in the original Malayalam.
We found no later court order. If you have solar in Kerala, ask your section office which rules it uses.

**Not worked out: gross metering.** The [2025 rules](https://dev.erckerala.org/api/storage/final-regulations/BDm5OZBLIuAbHoyTX0xoploDz82DbFy1O6klxxfS.pdf), stayed with the rest, let every home choose
it (Regulation 8.1, page 19). The home sells all of its solar power and buys all that it uses. Solar power
earns Rs 3.63 a unit, and Rs 7.50 in peak hours if it is supplied from a battery (Regulation 30.5,
page 45). That can make a battery worth more than the answers here allow for.

**The solar year ends on 31 March.** The [2020 rules](https://dev.erckerala.org/api/storage/final-regulations/E0cWWNYoa4k5QrVr5qliTZPepkm3JncnBp0za7eT.pdf) define the settlement period for solar as
October to September (Regulation 2 (bk), page 11). We settle on 31 March, as the regulator does when it
sets the rate for units left over: its [order](https://dev.erckerala.org/api/storage/orders/8OvIohGVkqtZsEt6eXpgIXQKKwuW77zq45NFXPZy.pdf) settles units as on 31 March 2025 (page 15).

## Unclear: Bihar's solar rule

When a home with solar is on time-of-day prices, Bihar's 2018 rule nets each part of the day first.
Units left over count as if they were made in the off-peak hours (clause 8.1). It can be read two ways:

- Left-over units can only cancel off-peak use, so solar made at noon does not cancel use in the evening.
- Left-over units can cancel use at any hour, up to the home's total.

The difference is large, and it can decide whether a battery pays. Maharashtra's rule has nearly the same
words. Its regulator settled the question in the [2025 order](https://www.mahadiscom.in/consumer/wp-content/uploads/2025/08/MSEDCL-MYT-Order_Case_no_217-of-2024.pdf), pages 570 and 571:
homes can use the units at any hour, and other customers only between 00:00 and 17:00. We found no such
decision in Bihar, so the file holds both readings.

## Left out

A rate with no official page is left out, not estimated. These could change the answer:

- **Bihar's subsidy in 2026-27.** The page we found is for 2025-26, when the first 125 units a month were
  free.
- **Bihar's electricity duty.** No official page with the current rate was found.
- **Kerala's two-month bills,** for homes without solar. The slabs are set per month. No official page was
  found that shows how a two-month reading is split.
- **Kerala's year-end payment under the 2020 rules.** The latest rate found is Rs 3.26, for units left on
  31 March 2025.
- **Whether Maharashtra bills its grid support charge yet.** This matters only to homes with a load above
  10 kW. The order says it starts once rooftop solar in the state reaches 5,000 MW, and that this has been
  reported. Until then the company keeps 12% of the units such homes send to the grid, if their solar is
  from 30 March 2020 or later.

- **The fuel surcharge,** in all three states. It changes from month to month. Each file names the highest
  one that we found in an official text, and the [one sentence](answer.md) is worked out without it and at
  that one.

Rebates that depend on how a bill is paid are also left out. Each file lists its own gaps with the reason.

## Checking

- `uv run python scripts/check_sources.py` downloads every document again and compares it with the
  SHA-256 of the file that was read. Web pages have no hash and can change without notice.
- The tests hold the rates, dates, limits and page numbers, typed a second time from the documents.
