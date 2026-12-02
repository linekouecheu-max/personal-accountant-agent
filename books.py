"""Personal accountant agent - the deterministic core. Turns Monarch Money pulls into report data + an email.

Usage: python3 books.py <inputs_dir> <YYYY-MM report month> [config.json]
  config defaults to config.json next to this script; ledger.json and employment.json (running state)
  are kept next to whichever config is used.
Inputs (all from Monarch MCP):
  cashflow_category.json  GetCashFlow month x category, >= 25 months ending at report month (the `data` array)
  income_merchant.json    GetCashFlow month x merchant, category_type=income, 12 months (the `data` array)
  networth.json           GetNetWorthHistory monthly snapshots, 13 months (the `snapshots` array)
  big_txns.json           largest non-transfer debits in the 3 months after the report month, one year earlier
Writes <inputs_dir>/books.json and <inputs_dir>/email.html, prints a summary.
"""
import json, sys, os, statistics as st, collections, html

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.join(HERE, "config.json")
STATE = os.path.dirname(CFG_PATH)
cfg = json.load(open(CFG_PATH))
d_in, month = sys.argv[1], sys.argv[2]
load = lambda n: json.load(open(os.path.join(d_in, n)))
cf, inc, nw = load("cashflow_category.json"), load("income_merchant.json"), load("networth.json")
big = load("big_txns.json") if os.path.exists(os.path.join(d_in, "big_txns.json")) else []

def add_months(m, k):
    y, mo = int(m[:4]), int(m[5:7]) - 1 + k
    return f"{y + mo // 12:04d}-{mo % 12 + 1:02d}"

piv = collections.defaultdict(lambda: collections.defaultdict(float))
for r in cf:
    piv[r["entity_name"]][r["month"][:7]] += r["amount"]
# Autodebited bills (config "autodebit_bills"): Monarch sometimes files the debit as a Transfer.
# A month with no posted payment gets the previous paid month's amount, so the books don't miss it.
imputed = collections.defaultdict(list)
for c in cfg.get("autodebit_bills", []):
    if c not in piv:
        continue
    last = None
    for m in sorted({r["month"][:7] for r in cf}):
        v = -piv[c][m]
        if last and v < 0.3 * last:
            piv[c][m] -= last - v
            imputed[m].append({"category": c, "amount": round(last - v)})
        elif v > 0:
            last = v
LIV, LIF = cfg["living"], cfg["lifestyle"]
t12 = [add_months(month, -i) for i in range(11, -1, -1)]
p12 = [add_months(month, -i) for i in range(23, 11, -1)]
spend = lambda cats, m: -sum(piv[c][m] for c in cats if c in piv)
INCOME_CATS = ["Paychecks", "Other Income", "Interest", "Business Income"]
def income_all(m):
    """Income = direct deposits from an employer or unemployment (EDD) only. Transfers, refunds,
    cashback, interest and reimbursements don't count."""
    ok = {x for pc in cfg["people"].values() for x in pc["income_merchants"]}
    ok |= {u.get("merchant") for u in cfg.get("unemployment", {}).values()}
    return sum(r["amount"] for r in inc if r["month"][:7] == m and r["entity_name"] in ok)
expense_all = lambda m: -sum(v[m] for k, v in piv.items() if k not in INCOME_CATS)

# --- income by person: base / bonus / equity ---
by_person = {}
for p, pc in cfg["people"].items():
    monthly = collections.defaultdict(float)
    for r in inc:
        if r["entity_name"] in pc["income_merchants"]:
            monthly[r["month"][:7]] += r["amount"]
    vals = [monthly[m] for m in t12]
    med = st.median([v for v in vals if v > 0] or [0])
    cap = cfg["bonus_threshold_x_median"] * med
    base = sum(min(v, cap) for v in vals)
    k401 = (cfg.get("retirement_contributions_annual", {}) or {}).get(p) or 0
    by_person[p] = {"person": p, "base_t12": round(base), "bonus_t12": round(sum(vals) - base),
                    "equity_t12": 0, "k401_t12": round(k401), "total_t12": round(sum(vals) + k401), "month_amount": round(monthly[month]),
                    "monthly": {m: round(monthly[m]) for m in t12}}
tot = sum(v["total_t12"] for v in by_person.values()) or 1
for v in by_person.values():
    v["share"] = round(v["total_t12"] / tot, 4)
names = list(cfg["people"])
# --- employment state: detect a new job from direct deposits (state kept in employment.json) ---
pre_flags = []
epath = os.path.join(STATE, "employment.json")
emp = json.load(open(epath)) if os.path.exists(epath) else {}
for p in cfg.get("not_working", []):
    emp.setdefault(p, {"status": "not_working", "since": cfg.get("not_working_since", {}).get(p, month),
                       "ended_employers": cfg.get("ended_employers", {}).get(p, []), "employer": None, "rate_mo": None})
pays = load("paychecks.json") if os.path.exists(os.path.join(d_in, "paychecks.json")) else []
unemployment_merchants = {v.get("merchant") for d in cfg.get("unemployment", {}).values() for v in [d]}
for p, e in emp.items():
    accts = cfg.get("deposit_accounts", {}).get(p, [])
    own_names = [n.lower() for n in cfg.get("person_names", {}).get(p, [])]
    mine = [t for t in pays if t["account"] in accts and t["amount"] > 0 and t["date"][:7] == month
            and t["merchant"] not in unemployment_merchants and not any(n in t["merchant"].lower() for n in own_names)]
    payroll = [t for t in mine if t["category"] == "Paychecks" and t["merchant"] not in e["ended_employers"]]
    if e["status"] == "not_working" and payroll and month > e["since"]:
        by_m = collections.Counter()
        for t in payroll:
            by_m[t["merchant"]] += t["amount"]
        employer = by_m.most_common(1)[0][0]
        first = min(t["date"] for t in payroll if t["merchant"] == employer)
        e.update({"status": "working", "employer": employer, "started": first})
        pre_flags.append({"severity": "warn", "title": f"New job detected for {p}: {employer}",
                          "detail": f"First direct deposit {first}. {p}'s share now uses this pay instead of unemployment. "
                                    f"Tell Claude {p}'s 401(k) contribution, employer match and bonus so the split includes them."})
    if e["status"] == "working" and e.get("employer"):
        checks = [t["amount"] for t in pays if t["account"] in accts and t["merchant"] == e["employer"] and t["date"][:7] == month]
        if checks:
            e["rate_mo"] = round(st.median(checks) * 26 / 12, 2)   # assumes biweekly pay
        if e["employer"] not in cfg["people"][p]["income_merchants"]:
            cfg["people"][p]["income_merchants"].append(e["employer"])
    if e["status"] == "not_working":
        for t in mine:
            if t["category"] != "Paychecks" and t["amount"] >= 2000:
                pre_flags.append({"severity": "info", "title": f"Possible paycheck for {p}: {t['merchant']} ${t['amount']:,.0f}",
                                  "detail": f"Deposited {t['date']} into {t['account']}, filed as {t['category']}. If it's pay from a new job, recategorize it as Paychecks in Monarch and next month's split will pick it up."})
json.dump(emp, open(epath, "w"), indent=1)
working_now = {p: emp.get(p, {}).get("status", "working") == "working" for p in names}

# Income basis "actual_month": take-home that actually arrived this month (pay, bonus, RSU vests,
# severance, unemployment), plus 401(k) (employee + match) averaged monthly while working.
by_merchant_month = collections.defaultdict(float)
for r in inc:
    by_merchant_month[(r["entity_name"], r["month"][:7])] += r["amount"]
if cfg.get("income_basis") in ("current", "actual_month"):
    for p in names:
        v, pc = by_person[p], cfg["people"][p]
        e = emp.get(p)
        working = working_now[p]
        unemp_m = (cfg.get("unemployment", {}).get(p) or {}).get("merchant")
        lumps = [ls for ls in cfg.get("lump_sums", []) if ls["person"] == p and ls["month"] == month]
        lump_merchants = {ls.get("merchant") for ls in lumps}
        employer_pay = sum(by_merchant_month[(m, month)] for m in pc["income_merchants"]
                           if m != unemp_m and m not in lump_merchants)
        pos = [x for x in v["monthly"].values() if x > 0]
        cap = cfg["bonus_threshold_x_median"] * (st.median(pos) if pos else 0)
        base_mo = min(employer_pay, cap) if cap else employer_pay
        bonus_mo = max(0, employer_pay - cap) if cap else 0
        # equity: RSU vests (take-home value) from config; future vest months use the last known vest
        eq = cfg.get("equity", {}).get(p) or {}
        equity_mo, equity_note = 0, ""
        if month in eq.get("vests", {}):
            equity_mo = eq["vests"][month]
        elif working and int(month[5:]) in eq.get("vest_months", []) and eq.get("vests"):
            last = sorted(eq["vests"])[-1]
            equity_mo, equity_note = eq["vests"][last], f"estimated from the {last} vest"
            pre_flags.append({"severity": "info", "title": f"{p}'s RSU vest estimated at ${equity_mo:,.0f}",
                              "detail": f"Vests aren't visible in Monarch. Share {p}'s payslip for this month's vest and Claude will use the real number."})
        k401 = ((cfg.get("retirement_contributions_annual") or {}).get(p) or 0)
        new_job = bool(e and e.get("employer"))
        k401_mo = k401 / 12 if working and not new_job else ((cfg.get("new_job_retirement_annual") or {}).get(p) or 0) / 12
        other = []
        if unemp_m and by_merchant_month[(unemp_m, month)] > 0:
            other.append(("Unemployment", by_merchant_month[(unemp_m, month)]))
        for ls in lumps:
            other.append((ls["label"], ls["amount"]))
        other_mo = sum(a for _, a in other)
        v.update({"base_mo": round(base_mo), "bonus_mo": round(bonus_mo), "equity_mo": round(equity_mo),
                  "equity_note": equity_note, "k401_mo": round(k401_mo),
                  "other_mo": round(other_mo), "other_label": ", ".join(k for k, _ in other) or "",
                  "status": ("working at " + e["employer"]) if new_job else ("working" if working else "not working"),
                  "total_mo": round(base_mo + bonus_mo + equity_mo + k401_mo + other_mo)})
    tot_mo = sum(by_person[p]["total_mo"] for p in names) or 1
    for p in names:
        by_person[p]["share"] = round(by_person[p]["total_mo"] / tot_mo, 4)

# --- this month ---
liv, lif = spend(LIV, month), spend(LIF, month)
split = []
for bucket, amt in (("Living", liv), ("Lifestyle", lif), ("Total", liv + lif)):
    row = {"bucket": bucket, "total": round(amt)}
    for p in names:
        row[p.lower()] = round(amt * by_person[p]["share"])
    split.append(row)

# --- missing fixed bills ---
flags = list(pre_flags)
pending = []
for c in cfg["fixed_bills"]:
    pb = cfg.get("paused_bills", {}).get(c)
    if c in cfg.get("autodebit_bills", []):
        continue
    if pb:
        who = pb.get("until_working") if isinstance(pb, dict) else None
        if who and working_now.get(who):
            flags.append({"severity": "info", "title": f"{c} deferral should end",
                          "detail": f"{who} is working again, so {c.lower()} payments will restart. They're expected in the books from now on."})
            if emp.get(who, {}).get("started", "")[:7] == month:
                continue  # first job month: don't call the payment missing yet
        else:
            continue
    hist = [-piv[c][m] for m in t12[:-1] if c in piv]
    paid = [h for h in hist if h > 50]
    if len(paid) >= 8 and (-piv[c][month] if c in piv else 0) < 0.3 * st.median(paid):
        amt = round(st.median(paid))
        pending.append({"category": c, "typical": amt})
        extra = ", ".join(f"{p} +${amt * by_person[p]['share']:,.0f}" for p in names)
        flags.append({"severity": "bad" if c == "Mortgage" else "warn", "title": f"No {c.lower()} payment posted in {month}",
                      "detail": f"It usually runs about ${amt:,}. Check that it was paid. When it posts, the fair split grows: {extra}."})

for x in imputed.get(month, []):
    flags.append({"severity": "info", "title": f"{x['category']} counted as paid (${x['amount']:,})",
                  "detail": f"It's an automatic debit, but Monarch filed it as a Transfer in {month}. Recategorize it in Monarch to keep the record clean."})

if not any((cfg.get("retirement_contributions_annual") or {}).values()):
    flags.append({"severity": "warn", "title": "401(k) contributions aren't in the split yet",
                  "detail": "Monarch shows 401(k) balances but not payroll contributions. Add each person's yearly 401(k) amount (own + employer match) to config.json."})

# --- lifestyle creep ---
lif_t12, lif_p12 = sum(spend(LIF, m) for m in t12), sum(spend(LIF, m) for m in p12)
liv_t12, liv_p12 = sum(spend(LIV, m) for m in t12), sum(spend(LIV, m) for m in p12)
creep = []
for c in LIF:
    if c not in piv:
        continue
    a, b = sum(-piv[c][m] for m in t12) / 12, sum(-piv[c][m] for m in p12) / 12
    if a - b >= 100:
        creep.append({"category": c.strip(), "prior_avg": round(b), "recent_avg": round(a), "change_abs": round(a - b),
                      "change_pct": round((a / b - 1) * 100) if b > 50 else None})
creep.sort(key=lambda r: -r["change_abs"])
lif_chg = (lif_t12 / lif_p12 - 1) * 100 if lif_p12 else 0
inc_t12 = sum(income_all(m) for m in t12)
if lif_chg > 10:
    top = ", ".join(f"{r['category']} (+${r['change_abs']:,}/mo)" for r in creep[:3])
    flags.insert(0, {"severity": "warn", "title": f"Lifestyle spending is up {lif_chg:.0f}% on the year before",
                     "detail": f"${lif_t12/12:,.0f}/mo over the last 12 months vs ${lif_p12/12:,.0f}/mo the 12 before. Biggest movers: {top}."})

# --- one-off jumps this month ---
for c in LIV + LIF:
    if c not in piv or c in cfg["fixed_bills"]:
        continue
    now, avg = -piv[c][month], sum(-piv[c][m] for m in t12[:-1]) / 11
    if now > 1000 and now > 2 * max(avg, 1):
        flags.append({"severity": "info", "title": f"{c.strip()} ran ${now:,.0f} in {month}",
                      "detail": f"About {now/max(avg,1):.1f}x its usual ${avg:,.0f}/mo."})

# --- new income sources ---
for r in inc:
    if r["month"][:7] == month:
        seen_before = any(x["entity_name"] == r["entity_name"] and x["month"][:7] < month for x in inc)
        known = any(r["entity_name"] in pc["income_merchants"] for pc in cfg["people"].values())
        if not seen_before and not known:
            flags.append({"severity": "info", "title": f"New income source: {r['entity_name']}",
                          "detail": f"${r['amount']:,.0f} in {month}. If it changes who earns what, the split moves next month."})

# --- upcoming spikes: next 3 months, same months last year ---
spikes = []
for k in (1, 2, 3):
    fut = add_months(month, k)
    ly = add_months(fut, -12)
    for c in LIV + LIF:
        if c not in piv or c in cfg["fixed_bills"]:
            continue
        val = -piv[c][ly]
        typical = sum(-piv[c][m] for m in p12 + t12 if m != ly) / 23
        if val > 1000 and (val > 1.8 * max(typical, 1) or val - typical > 3000):
            notes = [t for t in big if t["date"][:7] == ly and t["category"] == c]
            note = ", ".join(f"{t['merchant']} ${-t['amount']:,.0f}" for t in sorted(notes, key=lambda t: t["amount"])[:2])
            spikes.append({"month": fut, "category": c.strip(), "last_year": round(val), "typical": round(typical), "note": note})
    spikes.sort(key=lambda r: (r["month"], -r["last_year"]))

# --- monthly history + categories ---
monthly = [{"month": m, "living": round(spend(LIV, m)), "lifestyle": round(spend(LIF, m)), "income": round(income_all(m)) if any(r["month"][:7] == m for r in inc) else None}
           for m in p12 + t12]
MN = __import__('datetime').date(int(month[:4]), int(month[5:]), 1).strftime('%B')
for x in flags:
    x['title'] = x['title'].replace(f' in {month}', f' in {MN}')
    x['detail'] = x['detail'].replace(f' in {month}', f' in {MN}')
cats = sorted(({"category": c.strip(), "bucket": "Living" if c in LIV else "Lifestyle", "month_amount": round(-piv[c][month]),
                "avg12": round(sum(-piv[c][m] for m in t12) / 12)} for c in LIV + LIF if c in piv and abs(piv[c][month]) >= 1),
              key=lambda r: -r["month_amount"])

nw_sorted = sorted(nw, key=lambda r: r["date"])
nw_end = nw_sorted[-1]["net_worth"]
nw_start = next((r["net_worth"] for r in nw_sorted if r["date"][:7] == month), nw_sorted[-2]["net_worth"])
nw_yago = nw_sorted[0]["net_worth"]
summary = {"month": month, "income": round(income_all(month)), "spend": round(expense_all(month)), "living": round(liv),
           "lifestyle": round(lif), "net": round(income_all(month) - expense_all(month)), "net_worth": round(nw_end),
           "nw_change_month": round(nw_end - nw_start), "nw_change_year": round(nw_end - nw_yago),
           "lifestyle_t12_mo": round(lif_t12 / 12), "lifestyle_p12_mo": round(lif_p12 / 12), "lifestyle_change_pct": round(lif_chg, 1),
           "living_t12_mo": round(liv_t12 / 12), "living_p12_mo": round(liv_p12 / 12),
           "lifestyle_pct_income": round(lif_t12 / inc_t12 * 100, 1) if inc_t12 else None,
           **{f"share_{p.lower()}": round(by_person[p]["share"] * 100, 1) for p in names}}
income_rows = [{k: v for k, v in by_person[p].items() if k != "monthly"} for p in names]
for r in income_rows:
    r["share"] = round(r["share"] * 100, 1)

# --- settle-up: Living costs only. Who paid them (by account / card owner) vs fair share; running balance ---
settle = None
if os.path.exists(os.path.join(d_in, "living_by_account.json")) and cfg.get("payer_accounts"):
    lba = load("living_by_account.json")
    trf = load("transfers.json") if os.path.exists(os.path.join(d_in, "transfers.json")) else []
    owner = {a: p for p, accts in cfg["payer_accounts"].items() for a in accts}
    owner.update(cfg.get("card_payer", {}))
    names_of = cfg.get("person_names", {})
    paid = {p: {"accounts": 0.0, "cards": 0.0, "autodebit": 0.0, "sent_to_partner": 0.0} for p in names}
    unassigned = []
    for r in lba:
        amt = -r["amount"]
        p = owner.get(r["entity_name"])
        if p is None:
            if abs(amt) >= 1:
                unassigned.append(f"{r['entity_name']} ${amt:,.0f}")
            continue
        paid[p]["cards" if r["entity_name"] in cfg.get("card_payer", {}) else "accounts"] += amt
    for x in imputed.get(month, []):
        payer = cfg.get("autodebit_payer", {}).get(x["category"])
        if payer and x["category"] in LIV:
            paid[payer]["autodebit"] += x["amount"]
    auto_amounts = [x["amount"] for x in imputed.get(month, [])]
    for t in trf:
        p = cfg["payer_accounts"] and {a: q for q, accts in cfg["payer_accounts"].items() for a in accts}.get(t["account"])
        if not p or t["date"][:7] != month or t["amount"] >= 0 or t["category"] != "Transfer":
            continue
        amt = -t["amount"]
        if any(abs(amt - a) <= 1 for a in auto_amounts):
            continue
        partner = [q for q in names if q != p and any(n.lower() in t["merchant"].lower() for n in names_of.get(q, []))]
        own = any(n.lower() in t["merchant"].lower() for n in names_of.get(p, []))
        if partner and not own:
            paid[p]["sent_to_partner"] += amt
    tot_paid = {p: v["accounts"] + v["cards"] + v["autodebit"] for p, v in paid.items()}
    living_total = sum(tot_paid.values())
    settle_rows = []
    for p in names:
        fair = living_total * by_person[p]["share"]
        settle_rows.append({"person": p, "paid": round(tot_paid[p]), "cards": round(paid[p]["cards"]),
                            "direct": round(paid[p]["accounts"] + paid[p]["autodebit"]), "fair": round(fair),
                            "diff": round(tot_paid[p] - fair), "sent_to_partner": round(paid[p]["sent_to_partner"])})
    a_, b_ = names[0], names[1]
    month_diff = settle_rows[0]["diff"]  # >0: first person overpaid, second owes
    settled = settle_rows[1]["sent_to_partner"] - settle_rows[0]["sent_to_partner"]
    lpath = os.path.join(STATE, "ledger.json")
    ledger = json.load(open(lpath)) if os.path.exists(lpath) else {}
    ledger[month] = {"diff": month_diff, "settled": settled, "basis": "living"}
    json.dump(ledger, open(lpath, "w"), indent=1, sort_keys=True)
    bal = sum(v["diff"] - v["settled"] for m, v in ledger.items() if cfg.get("ledger_start", "0000") <= m <= month)
    owes, owed = (b_, a_) if bal > 0 else (a_, b_)
    settle = {"month": month, "living_paid": round(living_total), "household_paid": round(living_total),
              "month_owes": b_ if month_diff > 0 else a_, "month_owed": a_ if month_diff > 0 else b_,
              "month_amount": abs(month_diff), "settled": settled,
              "balance_owes": owes, "balance_owed": owed, "balance": abs(round(bal))}
    if unassigned:
        flags.append({"severity": "warn", "title": "Living costs on an account with no owner",
                      "detail": "; ".join(unassigned) + ". Left out of the settle-up. Tell Claude whose it is."})

# --- goal: invested assets toward the target ---
goal = None
if os.path.exists(os.path.join(d_in, "invested.json")):
    iv = sorted(load("invested.json"), key=lambda r: r["date"])
    now_v, yago = iv[-1]["invested"], iv[0]["invested"]
    target = cfg.get("invest_goal", 10_000_000)
    g = (now_v / yago) - 1 if yago else 0
    import math
    years = math.log(target / now_v) / math.log(1 + g) if g > 0 and now_v < target else None
    goal = {"target": target, "invested": round(now_v), "pct": round(now_v / target * 100, 1),
            "change_12m": round(now_v - yago), "growth_12m_pct": round(g * 100, 1),
            "years_at_pace": round(years, 1) if years else None, "remaining": round(target - now_v)}

out = {"summary": [summary], "split": split, "income": income_rows, "pending": pending, "flags": flags, "creep": creep[:8],
       "spikes": spikes, "monthly": monthly, "categories": cats,
       "settle": [settle] if settle else [], "settle_people": settle_rows if settle else [], "goal": [goal] if goal else [],
       "invested": [{"date": r["date"], "invested": round(r["invested"])} for r in iv] if goal else [],
       "networth": [{"date": r["date"], "net_worth": round(r["net_worth"])} for r in nw_sorted],
       "meta": [{"label": "books.py", "value": open(os.path.abspath(__file__)).read(), "type": "code", "lang": "python"},
                {"label": os.path.basename(CFG_PATH), "value": json.dumps(cfg, indent=1), "type": "code", "lang": "json"},
                {"label": "Input", "value": "Monarch Money: GetCashFlow (month x category, 24 months; month x income merchant, 12 months), GetNetWorthHistory"}]}
json.dump(out, open(os.path.join(d_in, "books.json"), "w"), indent=1)

# --- email ---
from datetime import date
mname = date(int(month[:4]), int(month[5:]), 1).strftime("%B %Y")
f = lambda x: f"${x:,.0f}"
sev_color = {"bad": "#b42318", "warn": "#b54708", "info": "#475467"}
e = html.escape
rows_split = "".join(
    f"<tr><td style='padding:6px 8px;border-top:1px solid #eaecf0'>{r['bucket']}</td>"
    f"<td style='padding:6px 8px;border-top:1px solid #eaecf0;text-align:right'>{f(r['total'])}</td>"
    + "".join(f"<td style='padding:6px 8px;border-top:1px solid #eaecf0;text-align:right'>{f(r[p.lower()])}</td>" for p in names)
    + "</tr>" for r in split)
flag_html = "".join(f"<li style='margin:0 0 8px'><b style='color:{sev_color[x['severity']]}'>{e(x['title'])}.</b> {e(x['detail'])}</li>" for x in flags[:5])
spike_html = "".join(f"<li style='margin:0 0 6px'><b>{date(int(s['month'][:4]), int(s['month'][5:]), 1).strftime('%b')}: {e(s['category'])}</b> ran {f(s['last_year'])} last year (usually {f(s['typical'])}/mo){' — ' + e(s['note']) if s['note'] else ''}</li>" for s in spikes[:6])
share_line = " / ".join(f"{p} {summary['share_' + p.lower()]:.0f}%" for p in names)
settle_html = ""
if settle:
    settle_html = (f"<div style='border:1px solid #d0d5dd;border-radius:8px;padding:12px 14px;margin:0 0 16px'>"
        f"<div style='font-size:13px;color:#475467'>SETTLE UP</div>"
        f"<div style='font-size:18px;margin:4px 0'><b>{settle['balance_owes']} owes {settle['balance_owed']} {f(settle['balance'])}</b></div>"
        f"<div style='color:#475467;font-size:14px'>Living costs only (housing, bills, groceries, kids, health, cars). This month: {settle['month_owed']} paid {f(settle['month_amount'])} more than their fair share. "
        + " · ".join(f"{r['person']} paid {f(r['paid'])} of living costs (fair share {f(r['fair'])})" for r in settle_rows)
        + (f". Paybacks counted: {f(abs(settle['settled']))}." if settle['settled'] else ".") + "</div></div>")
goal_html = ""
if goal:
    w = max(1, min(100, goal["pct"]))
    pace = f"At the last 12 months' pace (+{goal['growth_12m_pct']}%), about {goal['years_at_pace']} years to go." if goal["years_at_pace"] else ""
    goal_html = (f"<div style='margin:0 0 16px'><div style='font-size:13px;color:#475467'>ROAD TO {f(goal['target'])} INVESTED</div>"
        f"<div style='font-size:16px;margin:4px 0'><b>{f(goal['invested'])}</b> · {goal['pct']}%</div>"
        f"<div style='background:#eaecf0;border-radius:6px;height:12px;overflow:hidden'><div style='background:#1d4ed8;height:12px;width:{w}%'></div></div>"
        f"<div style='color:#475467;font-size:13px;margin-top:4px'>{'+' if goal['change_12m']>=0 else '−'}{f(abs(goal['change_12m']))} over 12 months. {pace}</div></div>")
email = f"""<div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#101828;max-width:620px;line-height:1.5">
<h2 style="margin:0 0 4px;font-size:20px">{e(cfg.get("book_title", "Household monthly book"))} — {mname}</h2>
<p style="margin:0 0 16px;color:#475467">Income {f(summary['income'])} · Spending {f(summary['spend'])} · Net {('+' if summary['net']>=0 else '−')}{f(abs(summary['net']))} · Net worth {f(summary['net_worth'])} ({('+' if summary['nw_change_month']>=0 else '−')}{f(abs(summary['nw_change_month']))} this month, {('+' if summary['nw_change_year']>=0 else '−')}{f(abs(summary['nw_change_year']))} over 12 months)</p>
{settle_html}{goal_html}
<h3 style="font-size:15px;margin:16px 0 6px">Fair split for {mname}</h3>
<p style="margin:0 0 8px;color:#475467">Pro-rata on what each of you took home this month (pay, bonus, RSU vests, severance, unemployment) plus 401(k) with match: <b>{share_line}</b>.</p>
<table style="border-collapse:collapse;width:100%;font-size:14px"><tr style="color:#475467;text-align:left"><th style="padding:6px 8px">Bucket</th><th style="padding:6px 8px;text-align:right">Spent</th>{''.join(f"<th style='padding:6px 8px;text-align:right'>{p}</th>" for p in names)}</tr>{rows_split}</table>
<h3 style="font-size:15px;margin:20px 0 6px">Flags</h3><ul style="padding-left:18px;margin:0">{flag_html or '<li>Nothing unusual.</li>'}</ul>
<h3 style="font-size:15px;margin:20px 0 6px">Coming up (from last year)</h3><ul style="padding-left:18px;margin:0">{spike_html or '<li>No spikes expected.</li>'}</ul>
<p style="margin:24px 0 0"><a href="{cfg['dashboard_url']}" style="background:#1d4ed8;color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none;display:inline-block">Open the full report</a></p>
<p style="margin:16px 0 0;color:#98a2b3;font-size:12px">From Monarch data, generated {date.today().isoformat()}. RSU vests come from payslips because Monarch can't see them.</p></div>"""
open(os.path.join(d_in, "email.html"), "w").write(email)
print(json.dumps({"summary": summary, "split": split, "flags": [x["title"] for x in flags], "spikes": len(spikes)}, indent=1))
