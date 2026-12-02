"""Generate a fully synthetic month of Monarch-style inputs for the demo household (Alex & Sam).

Every name, merchant, account and amount here is made up. Nothing comes from a real household.

Usage: python3 examples/make_sample_data.py   -> writes examples/sample_inputs/2026-11/*.json
"""
import json, os, random

random.seed(7)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "sample_inputs", "2026-11")
os.makedirs(OUT, exist_ok=True)
MONTH = "2026-11"


def add_months(m, k):
    y, mo = int(m[:4]), int(m[5:7]) - 1 + k
    return f"{y + mo // 12:04d}-{mo % 12 + 1:02d}"


months = [add_months(MONTH, -i) for i in range(24, -1, -1)]  # 25 months ending MONTH
recent = set(months[-12:])

# typical monthly spend per category (positive dollars); lifestyle grows ~30% in the last 12 months
LIVING = {"Mortgage": 4200, "Groceries": 1400, "Gas & Electric": 180, "Internet & Cable": 80, "Phone": 120,
          "Auto Payment": 550, "Gas": 160, "Insurance": 240, "Child Care": 1600, "Child Activities": 300,
          "Medical": 150, "Education": 200}
LIFESTYLE = {"Travel & Vacation": 900, "Restaurants & Bars": 600, "Takeout": 150, "Coffee Shops": 60,
             "Shopping": 500, "Clothing": 300, "Electronics": 100, "Entertainment & Recreation": 150,
             "Personal": 120, "Fitness": 90, "Gifts": 80}
SPIKES = {("Travel & Vacation", 12): 3800, ("Electronics", 1): 2400, ("Education", 2): 3500,
          ("Auto Maintenance", 1): 1900, ("Clothing", 11): 1600}

cash = []
for m in months:
    mo = int(m[5:])
    for cat, base in list(LIVING.items()) + list(LIFESTYLE.items()) + [("Auto Maintenance", 60)]:
        amt = base if cat == "Mortgage" else base * random.uniform(0.75, 1.25)
        if cat in LIFESTYLE and m in recent:
            amt *= 1.3
        amt += SPIKES.get((cat, mo), 0)
        cash.append({"entity_name": cat, "month": m + "-01", "amount": -round(amt, 2)})
    pay = 2 * 5500 + 2 * 3800 + (25000 if mo == 3 else 0)
    cash.append({"entity_name": "Paychecks", "month": m + "-01", "amount": pay})

income = []
for m in months[-12:]:
    income.append({"entity_name": "Acme Corp", "month": m + "-01", "amount": 11000 + (25000 if m.endswith("-03") else 0)})
    income.append({"entity_name": "Globex", "month": m + "-01", "amount": 7600})
    income.append({"entity_name": "Bank Cashback", "month": m + "-01", "amount": 35})  # not income: ignored

nw, inv, v_nw, v_inv = [], [], 1_150_000, 820_000
for m in months[-13:] + [MONTH]:
    d = m + "-01" if len(nw) < 13 else "2026-11-30"
    v_nw *= random.uniform(1.004, 1.022)
    v_inv *= random.uniform(1.004, 1.028)
    nw.append({"date": d, "net_worth": round(v_nw), "assets_balance": round(v_nw * 1.6), "liabilities_balance": -round(v_nw * 0.6)})
    inv.append({"date": d, "invested": round(v_inv)})

big = [{"date": "2025-12-20", "merchant": "Seaside Resort", "amount": -3600, "category": "Travel & Vacation"},
       {"date": "2026-01-14", "merchant": "Gadget Store", "amount": -2300, "category": "Electronics"},
       {"date": "2026-01-22", "merchant": "Corner Garage", "amount": -1800, "category": "Auto Maintenance"},
       {"date": "2026-02-03", "merchant": "Tutoring Center", "amount": -3400, "category": "Education"}]

living_nov = -sum(r["amount"] for r in cash if r["month"][:7] == MONTH and r["entity_name"] in LIVING)
shares = {"Checking (...1111)": 0.30, "Checking (...2222)": 0.10, "Card A (...4444)": 0.35, "Card B (...5555)": 0.25}
living_by_account = [{"entity_name": a, "amount": -round(living_nov * s, 2)} for a, s in shares.items()]

transfers = [
    {"date": "2026-11-05", "merchant": "Card A Payment", "amount": -3100.0, "category": "Credit Card Payment", "account": "Checking (...1111)"},
    {"date": "2026-11-06", "merchant": "Card B Payment", "amount": -2400.0, "category": "Credit Card Payment", "account": "Checking (...2222)"},
    {"date": "2026-11-18", "merchant": "Sam Example", "amount": -400.0, "category": "Transfer", "account": "Checking (...1111)"},
    {"date": "2026-11-20", "merchant": "Brokerage", "amount": -2000.0, "category": "Transfer", "account": "Checking (...1111)"},
]
paychecks = [
    {"date": "2026-11-06", "merchant": "Acme Corp", "amount": 5500.0, "category": "Paychecks", "account": "Checking (...1111)"},
    {"date": "2026-11-20", "merchant": "Acme Corp", "amount": 5500.0, "category": "Paychecks", "account": "Checking (...1111)"},
    {"date": "2026-11-13", "merchant": "Globex", "amount": 3800.0, "category": "Paychecks", "account": "Checking (...2222)"},
    {"date": "2026-11-27", "merchant": "Globex", "amount": 3800.0, "category": "Paychecks", "account": "Checking (...2222)"},
]

for name, data in {"cashflow_category": cash, "income_merchant": income, "networth": nw, "invested": inv,
                   "big_txns": big, "living_by_account": living_by_account, "transfers": transfers,
                   "paychecks": paychecks}.items():
    json.dump(data, open(os.path.join(OUT, name + ".json"), "w"), indent=1)
print("wrote", OUT)
