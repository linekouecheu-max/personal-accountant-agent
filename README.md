# Personal Accountant AI Agent

An AI agent that closes a two-income household's books every month: no spreadsheet, no
manual reconciliation. On the 1st of each month it pulls the previous month from
[Monarch Money](https://www.monarchmoney.com/), works out who owes whom, flags lifestyle
creep and upcoming spending spikes, tracks progress toward an investing goal, refreshes a
dashboard, and emails both partners a summary they can read in five minutes.

Built with Claude (Claude Code scheduled task + MCP connectors for Monarch Money and Gmail).

> Everything in this repository is synthetic. The demo household ("Alex" and "Sam"),
> their employers, accounts and amounts are made up.

## The problem it solves

In a pro-rata household, each partner pays for shared living costs in proportion to what
they bring in. Doing that by hand every month is tedious and error-prone:

- Pay arrives on different schedules; bonuses and RSU vests arrive in lumps.
- Bank feeds mislabel things: a mortgage autodebit filed as a "transfer", a reimbursement filed as "income".
- Each partner pays some bills from their own checking account and others on credit cards.
- Income changes: someone gets a bonus, loses a job, or starts a new one.

## What the agent does each month

1. **Pulls data** from Monarch through its MCP connector: cash flow by category, income by
   payer, net worth, investments, card payments and deposits.
2. **Computes the books** with a deterministic Python core (`books.py`), so the numbers are
   reproducible and auditable. The model orchestrates; it doesn't do the arithmetic.
3. **Refreshes a dashboard** and **emails both partners** a short summary with a link to it.
4. **Flags what needs a human:** a new income source, an estimated RSU vest, a bill that
   didn't post, a card paid by the "wrong" partner.

## The money rules (encoded in `books.py`)

| Rule | Why |
|---|---|
| Only direct deposits from an employer or unemployment benefits count as income | Transfers, refunds, cashback and reimbursements aren't earnings |
| Pay, bonuses, severance and RSU vests count **in the month they arrive**, after tax | The split follows the money actually brought in that month |
| 401(k) (employee + employer match) is averaged monthly while working | It's compensation that never hits the bank account |
| Only **Living** costs are settled between partners | Housing, bills, groceries, kids, health, cars are shared; lifestyle spending is each person's own |
| Each card's spending counts for whoever pays that card's bill | Matches how the household actually pays |
| A running balance carries month to month; a transfer to the partner pays it down | Settle up whenever convenient |
| Autodebited bills (e.g. the mortgage) are counted even if mislabeled, with a flag | Bank-feed categorization isn't reliable |
| A paycheck from a new employer flips a partner back to "working" and rebalances | No manual update when someone starts a job |

## Also in the report

- **Lifestyle creep:** lifestyle spending over the last 12 months vs the 12 before, and the categories driving it.
- **Upcoming spikes:** categories that ran well above normal in the next three months last year (holiday travel, tuition, car maintenance).
- **Road to the investing goal:** invested assets (excluding the home) against a target, with years-to-goal at the recent pace.

## Repository layout

```
books.py                     deterministic core: Monarch pulls -> report data + email
agent/AGENT.md               the agent's instructions (scheduled monthly)
examples/config.example.json demo household configuration (synthetic)
examples/make_sample_data.py generates a synthetic month of Monarch-style inputs
examples/sample_inputs/2026-11/
    *.json                   synthetic inputs
    books.json               generated report data
    email.html               generated email (open it in a browser)
```

## Try it

```bash
python3 examples/make_sample_data.py
python3 books.py examples/sample_inputs/2026-11 2026-11 examples/config.example.json
open examples/sample_inputs/2026-11/email.html
```

No dependencies beyond the Python 3 standard library.

## Privacy by design

The real household's configuration, settle-up ledger, employment state and monthly data
never enter this repository. `.gitignore` is an allow-list: it ignores everything and lets
through only the files named in it, so a new data file stays private unless someone adds
it on purpose.
