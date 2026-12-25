# The one sentence

`answer()` in [`answer.py`](../src/batteryornot/answer.py) says whether a home battery pays: yes, no, or
it depends. It is not financial advice.

## What it is given

- A range of battery prices and of lifetimes
- For each way to read the rules, the yearly cost of every option: without a battery at any price, and
  with a battery at each price and lifetime of the range
- What the bill leaves out

It does not turn a price and a lifetime into a yearly amount. Whoever works out the costs does that, and
has to say how. Nothing in this project does it yet.

## When it says what

A battery pays at a price and lifetime if the cheapest option with one costs less than the cheapest
without one. Changing when the car charges is one of the options without. A tie does not pay.

| Sentence | When |
|---|---|
| Yes | It pays at every price and lifetime given, under every reading, and nothing below is open |
| No | It pays at none of them, under every reading, and nothing below is open |
| It depends | Anything else |

It depends, and the sentence says on what, if:

- the answer changes with the price or the lifetime. A turning point is given as the two neighbouring
  values of the range that it lies between. Nothing is guessed between them. One point is given for the
  whole range only if the answer changes there at every value of the other and under every reading.
  Otherwise the sentence gives the point at one value and says that it differs elsewhere. All the changes
  are returned with the sentence
- it changes with the way the rules are read
- the solar rules are in dispute and only one set of them could be run, as for net billing in Kerala
- the bill leaves out something that could change the answer. It is named, however small it may be

Every value of the range is checked, not only its ends, because costs need not rise or fall evenly: the
rules are tuned on other homes than those they are measured on. Values between those given are not
checked.

With the tariff files as they are, the last point means that no Bihar or Kerala home gets a yes or a no,
and no Maharashtra home with a load above 10 kW.
