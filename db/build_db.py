"""Create the sample reconciliation database, load synthetic data and set up the restricted user.

    python db/build_db.py

Reads connection settings from .env (see .env.example). Needs a MySQL account that can create
databases and users (for example root). Everything generated here is synthetic: a fixed random
seed makes every run produce the same data.
"""
from __future__ import annotations

import math
import os
import random
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from assistant.config import settings  # noqa: E402

SEED = 42
START = date(2026, 1, 1)
SNAPSHOT = date(2026, 11, 30)
N_LEDGER = 18_000
N_BANK_ONLY = 700

CURRENCIES = [  # code, name, USD value of one unit at the snapshot date (illustrative, not market data)
    ("USD", "US Dollar", 1.0), ("EUR", "Euro", 1.085), ("GBP", "Pound Sterling", 1.27),
    ("INR", "Indian Rupee", 0.0118), ("JPY", "Japanese Yen", 0.0066), ("SGD", "Singapore Dollar", 0.745),
    ("AUD", "Australian Dollar", 0.655), ("CAD", "Canadian Dollar", 0.725),
]

ACCOUNTS = [  # entity, bank, currency, country, region, type, active, relative volume
    ("Meridian US Inc", "Harbour National Bank", "USD", "US", "AMERICAS", "OPERATING", 1, 22),
    ("Meridian US Inc", "Harbour National Bank", "USD", "US", "AMERICAS", "COLLECTIONS", 1, 10),
    ("Meridian Canada Inc", "Maple Crest Bank", "CAD", "CA", "AMERICAS", "OPERATING", 1, 6),
    ("Meridian UK Ltd", "Crown Thames Bank", "GBP", "GB", "EMEA", "OPERATING", 1, 11),
    ("Meridian UK Ltd", "Crown Thames Bank", "GBP", "GB", "EMEA", "COLLECTIONS", 1, 5),
    ("Meridian Europe BV", "Rhine Kredit", "EUR", "NL", "EMEA", "OPERATING", 1, 12),
    ("Meridian Europe BV", "Rhine Kredit", "EUR", "NL", "EMEA", "COLLECTIONS", 1, 5),
    ("Meridian Europe BV", "Nordsee Handelsbank", "EUR", "DE", "EMEA", "OPERATING", 0, 1),
    ("Meridian India Pvt Ltd", "Sahyadri Bank", "INR", "IN", "APAC", "OPERATING", 1, 10),
    ("Meridian India Pvt Ltd", "Sahyadri Bank", "INR", "IN", "APAC", "PAYROLL", 1, 2),
    ("Meridian Singapore Pte Ltd", "Merlion Bank", "SGD", "SG", "APAC", "OPERATING", 1, 6),
    ("Meridian Singapore Pte Ltd", "Merlion Bank", "USD", "SG", "APAC", "OPERATING", 1, 4),
    ("Meridian Japan KK", "Sakura Trust Bank", "JPY", "JP", "APAC", "OPERATING", 1, 4),
    ("Meridian Australia Pty Ltd", "Southern Cross Bank", "AUD", "AU", "APAC", "OPERATING", 1, 4),
]

NAME_A = ["Apex", "Bluewater", "Cobalt", "Dunmore", "Everline", "Fairhaven", "Granite", "Halcyon", "Ironbridge",
          "Juniper", "Kestrel", "Lakeshore", "Monarch", "Northgate", "Orchid", "Pinnacle", "Quantum", "Redwood",
          "Silverline", "Tidewater", "Umber", "Vantage", "Westbrook", "Yarrow", "Zenith", "Amberfield", "Brightwell",
          "Clearwater", "Driftwood", "Eastgate", "Foxglove", "Greystone", "Highmoor", "Kingsway", "Larkspur"]
NAME_B = [("Logistics", "Transport"), ("Freight", "Transport"), ("Foods", "Food & Beverage"),
          ("Beverages", "Food & Beverage"), ("Technologies", "Technology"), ("Software", "Technology"),
          ("Chemicals", "Chemicals"), ("Textiles", "Manufacturing"), ("Components", "Manufacturing"),
          ("Steel", "Manufacturing"), ("Pharma", "Healthcare"), ("Medical", "Healthcare"), ("Energy", "Energy"),
          ("Packaging", "Manufacturing"), ("Retail", "Retail"), ("Media", "Media"), ("Consulting", "Professional Services"),
          ("Advisory", "Professional Services"), ("Travel", "Travel"), ("Telecom", "Telecom")]
COUNTRIES = [("US", "Inc", 24), ("GB", "Ltd", 14), ("IN", "Pvt Ltd", 16), ("DE", "GmbH", 9), ("NL", "BV", 6),
             ("SG", "Pte Ltd", 7), ("JP", "KK", 5), ("AU", "Pty Ltd", 5), ("CA", "Inc", 6), ("FR", "SA", 5), ("AE", "LLC", 3)]

STAFF = [("Asha Verma", "APAC Recon", "Analyst"), ("Daniel Okafor", "EMEA Recon", "Senior Analyst"),
         ("Mei Lin Tan", "APAC Recon", "Team Lead"), ("Carlos Mendes", "Americas Recon", "Analyst"),
         ("Priya Nair", "APAC Recon", "Analyst"), ("Tom Whitaker", "EMEA Recon", "Team Lead"),
         ("Sofia Rossi", "EMEA Recon", "Analyst"), ("Jordan Blake", "Americas Recon", "Senior Analyst"),
         ("Hana Sato", "APAC Recon", "Analyst"), ("Grace Kim", "Americas Recon", "Team Lead")]

ROOT_CAUSE = {
    "MISSING_IN_BANK": ["Payment released late", "Payment rejected by bank", "Incorrect reference"],
    "AMOUNT_MISMATCH": ["Bank fee deducted", "Short payment", "Rounding"],
    "FX_DIFFERENCE": ["FX rate difference"],
    "MISSING_IN_LEDGER": ["Bank fee not booked", "Unidentified receipt", "Interest not booked"],
    "DUPLICATE": ["Duplicate debit by bank", "Duplicate payment"],
    "TIMING": ["Timing difference"],
}
TEAM = {"AMERICAS": "Americas Recon", "EMEA": "EMEA Recon", "APAC": "APAC Recon"}


def month_start(d: date) -> date:
    return d.replace(day=1)


def generate() -> dict[str, list[tuple]]:
    rng = random.Random(SEED)
    days = (SNAPSHOT - START).days

    # ---- reference data -------------------------------------------------------------------
    currencies = [(c, n, r) for c, n, r in CURRENCIES]
    months = [date(2026, m, 1) for m in range(1, 12)]
    fx: dict[tuple[date, str], float] = {}
    for code, _, snap in CURRENCIES:
        rate = snap
        for m in reversed(months):  # walk backwards from the snapshot rate
            fx[(m, code)] = round(rate, 8)
            if code != "USD":
                rate *= 1 + rng.uniform(-0.018, 0.018)
    fx_rates = [(m, code, fx[(m, code)]) for m in months for code, _, _ in CURRENCIES]

    accounts = []
    for i, (entity, bank, ccy, country, region, typ, active, _w) in enumerate(ACCOUNTS, start=1):
        number = "".join(rng.choice("0123456789") for _ in range(14))
        accounts.append((i, entity, bank, number, ccy, country, region, typ, active))
    acct_weight = [a[-1] for a in ACCOUNTS]

    counterparties, used = [], set()
    while len(counterparties) < 320:
        a, (b, industry) = rng.choice(NAME_A), rng.choice(NAME_B)
        country, suffix, _ = rng.choices(COUNTRIES, weights=[c[2] for c in COUNTRIES])[0]
        name = f"{a} {b} {suffix}"
        if name in used:
            continue
        used.add(name)
        ctype = rng.choices(["SUPPLIER", "CUSTOMER", "INTERCOMPANY"], weights=[60, 35, 5])[0]
        risk = rng.choices(["LOW", "MEDIUM", "HIGH"], weights=[60, 30, 10])[0]
        onboarded = date(2018, 1, 1) + timedelta(days=rng.randrange(0, 2900))
        counterparties.append((len(counterparties) + 1, name, ctype, country, industry, risk, onboarded))
    suppliers = [c for c in counterparties if c[2] != "CUSTOMER"]
    customers = [c for c in counterparties if c[2] != "SUPPLIER"]
    zipf = lambda items: [1 / (i + 4) ** 0.9 for i in range(len(items))]  # a few names dominate volume
    sup_w, cus_w = zipf(suppliers), zipf(customers)

    staff = [(i, n, n.lower().replace(" ", ".") + "@meridian.example", team, title,
              round(rng.uniform(2800, 9500), 2)) for i, (n, team, title) in enumerate(STAFF, start=1)]

    # ---- transactions ---------------------------------------------------------------------
    ledger, bank, matches, breaks = [], [], [], []
    next_le, next_bt, next_m, next_b = 100_001, 500_001, 1, 1

    def usd(amount: float, ccy: str, d: date) -> float:
        return round(amount * fx[(month_start(d), ccy)], 2)

    def priority(amount_usd: float) -> str:
        return "LOW" if amount_usd < 5_000 else "MEDIUM" if amount_usd < 50_000 else "HIGH" if amount_usd < 250_000 else "CRITICAL"

    def lifecycle(opened: date, amount_usd: float) -> tuple[str, date | None]:
        """Decide whether a break is still open at the snapshot date; older breaks are mostly closed."""
        age = (SNAPSHOT - opened).days
        if age <= 7:
            w = [55, 25, 20, 0]
        elif age <= 30:
            w = [20, 25, 52, 3]
        elif age <= 90:
            w = [4, 8, 82, 6]
        else:
            w = [1, 2.5, 88.5, 8]
        status = rng.choices(["OPEN", "INVESTIGATING", "RESOLVED", "WRITTEN_OFF"], weights=w)[0]
        if status == "WRITTEN_OFF" and amount_usd >= 1_000:  # policy: only small breaks may be written off
            status = "RESOLVED"
        if status in ("RESOLVED", "WRITTEN_OFF") and age < 1:
            status = "OPEN"
        resolved = None
        if status in ("RESOLVED", "WRITTEN_OFF"):
            resolved = opened + timedelta(days=min(age, max(1, int(rng.triangular(1, 40, 4)))))
        return status, resolved

    def add_break(acct, ccy, side, le_id, bt_id, cp_id, btype, amount, opened, forced_open=False):
        nonlocal next_b
        amount = round(abs(amount), 2)
        a_usd = usd(amount, ccy, opened)
        status, resolved = ("OPEN", None) if forced_open else lifecycle(opened, a_usd)
        is_open = 1 if status in ("OPEN", "INVESTIGATING") else 0
        age = ((resolved or SNAPSHOT) - opened).days
        cause = None if is_open else rng.choice(ROOT_CAUSE[btype])
        breaks.append((next_b, acct[0], ccy, side, le_id, bt_id, cp_id, btype, amount, a_usd, opened, status,
                       is_open, resolved, age, priority(a_usd), TEAM[acct[6]], cause))
        next_b += 1
        return status, resolved

    def add_bank(acct, value_date, direction, amount, ref, narrative, status):
        nonlocal next_bt
        ccy = acct[4]
        bank.append([next_bt, acct[0], value_date, value_date, direction, round(amount, 2), ccy,
                     usd(amount, ccy, value_date), ref, narrative[:120], status])
        next_bt += 1
        return next_bt - 1

    def add_match(le_id, bt_id, rule, diff, gap, matched):
        nonlocal next_m
        matches.append((next_m, le_id, bt_id, rule, round(diff, 2), gap, min(matched, SNAPSHOT)))
        next_m += 1

    for _ in range(N_LEDGER):
        acct = rng.choices(accounts, weights=acct_weight)[0]
        ccy, typ = acct[4], acct[7]
        direction = "RECEIPT" if typ == "COLLECTIONS" else "PAYMENT" if typ == "PAYROLL" else rng.choices(["PAYMENT", "RECEIPT"], weights=[85, 15])[0]
        cp = rng.choices(suppliers, weights=sup_w)[0] if direction == "PAYMENT" else rng.choices(customers, weights=cus_w)[0]
        value_date = START + timedelta(days=rng.randrange(0, days + 1))
        entry_date = max(START, value_date - timedelta(days=rng.choice([0, 0, 1, 1, 2, 3])))
        method = (rng.choices(["WIRE", "ACH", "CARD", "CHEQUE", "DIRECT_DEBIT"], weights=[35, 40, 10, 10, 5])[0]
                  if direction == "PAYMENT" else rng.choices(["WIRE", "ACH", "CHEQUE", "DIRECT_DEBIT"], weights=[50, 35, 10, 5])[0])
        amount_usd_target = min(3_000_000, max(50, rng.lognormvariate(math.log(6_000), 1.45)))
        amount = round(amount_usd_target / fx[(month_start(value_date), ccy)], 0 if ccy in ("JPY", "INR") else 2)
        le_id = next_le
        next_le += 1
        inv_ref = None if rng.random() < 0.08 else f"INV-2026-{rng.randrange(10000, 99999)}"
        pay_ref = f"PMT{le_id}"
        bank_dir = "DEBIT" if direction == "PAYMENT" else "CREDIT"
        narrative = f"{method} {cp[1].upper()} {pay_ref}"
        le_status = "MATCHED"

        gap = rng.choices([0, 1, 2], weights=[70, 20, 10])[0]
        bank_date = value_date + timedelta(days=gap)
        u = rng.random()
        if bank_date > SNAPSHOT or (value_date >= SNAPSHOT - timedelta(days=2) and rng.random() < 0.5):
            # not on the bank statement yet at the snapshot date
            add_break(acct, ccy, "LEDGER", le_id, None, cp[0], "TIMING", amount, value_date, forced_open=True)
            le_status = "UNMATCHED"
        elif u < 0.875:
            bt = add_bank(acct, bank_date, bank_dir, amount, f"BK{next_bt}", narrative, "MATCHED")
            add_match(le_id, bt, "EXACT", 0, gap, bank_date + timedelta(days=rng.choice([0, 0, 1])))
        elif u < 0.92:
            diff = rng.choice([-1, 1]) * round(rng.uniform(0.01, 0.50), 2)
            bt = add_bank(acct, bank_date, bank_dir, amount + diff, f"BK{next_bt}", narrative, "MATCHED")
            add_match(le_id, bt, "TOLERANCE", diff, gap, bank_date + timedelta(days=rng.choice([0, 1])))
        else:
            # auto-matching failed: raise a break
            opened = min(SNAPSHOT, value_date + timedelta(days=rng.choice([1, 2])))
            kind = rng.choices(["MISSING_IN_BANK", "AMOUNT_MISMATCH", "FX_DIFFERENCE"], weights=[45, 35, 20])[0]
            if kind == "FX_DIFFERENCE" and ccy == "USD":
                kind = "AMOUNT_MISMATCH"
            if kind == "MISSING_IN_BANK":
                diff, break_amount = 0.0, amount
            elif kind == "AMOUNT_MISMATCH":
                diff = -round(amount * rng.uniform(0.01, 0.15), 2)
                break_amount = diff
            else:
                diff = rng.choice([-1, 1]) * round(amount * rng.uniform(0.002, 0.025), 2)
                break_amount = diff
            status, resolved = add_break(acct, ccy, "LEDGER", le_id, None, cp[0], kind, break_amount, opened)
            if status == "RESOLVED":
                bdate = bank_date if kind != "MISSING_IN_BANK" else min(SNAPSHOT, resolved)
                bt = add_bank(acct, bdate, bank_dir, amount + diff, f"BK{next_bt}", narrative, "MATCHED")
                add_match(le_id, bt, "MANUAL", diff, (bdate - value_date).days, resolved)
            else:
                le_status = "UNMATCHED"
                if kind != "MISSING_IN_BANK":  # the bank line exists but is also unmatched
                    bt = add_bank(acct, bank_date, bank_dir, amount + diff, f"BK{next_bt}", narrative, "UNMATCHED")
                    breaks[-1] = breaks[-1][:5] + (bt,) + breaks[-1][6:]

        ledger.append((le_id, acct[0], cp[0], entry_date, value_date, direction, method, amount, ccy,
                       usd(amount, ccy, value_date), inv_ref, pay_ref, le_status))

    # ---- items that appear only on the bank statement ------------------------------------------
    matched_bank = [b for b in bank if b[10] == "MATCHED" and b[4] == "DEBIT"]
    for _ in range(N_BANK_ONLY):
        kind = rng.choices(["FEE", "RECEIPT", "DUPLICATE"], weights=[45, 40, 15])[0]
        if kind == "DUPLICATE":
            src = rng.choice(matched_bank)
            acct = accounts[src[1] - 1]
            vd = min(SNAPSHOT, src[2] + timedelta(days=rng.choice([0, 1])))
            amount, direction, narrative, btype = src[5], "DEBIT", src[9], "DUPLICATE"
        else:
            acct = rng.choices(accounts, weights=acct_weight)[0]
            vd = START + timedelta(days=rng.randrange(0, days + 1))
            rate = fx[(month_start(vd), acct[4])]
            if kind == "FEE":
                amount, direction = round(rng.uniform(5, 150) / rate, 2), "DEBIT"
                narrative = rng.choice(["BANK CHARGES", "WIRE FEE", "ACCOUNT MAINTENANCE FEE", "FX COMMISSION"])
            else:
                amount, direction = round(min(900_000, rng.lognormvariate(math.log(4_000), 1.2)) / rate, 2), "CREDIT"
                narrative = rng.choice(["INWARD REMITTANCE UNKNOWN REF", "CREDIT TRANSFER NO REFERENCE", "INTEREST CREDIT"])
            btype = "MISSING_IN_LEDGER"
        ccy = acct[4]
        bt = add_bank(acct, vd, direction, amount, f"BK{next_bt}", narrative, "UNMATCHED")
        opened = min(SNAPSHOT, vd + timedelta(days=1))
        status, resolved = add_break(acct, ccy, "BANK", None, bt, None, btype, amount, opened)
        if status == "RESOLVED" and btype == "MISSING_IN_LEDGER":
            # the missing entry was booked in the ledger and matched by hand
            le_id = next_le
            next_le += 1
            cp = rng.choice(suppliers if direction == "DEBIT" else customers)
            ledger.append((le_id, acct[0], cp[0], resolved, vd, "PAYMENT" if direction == "DEBIT" else "RECEIPT",
                           "WIRE", amount, ccy, usd(amount, ccy, vd), None, f"PMT{le_id}", "MATCHED"))
            bank[-1][10] = "MATCHED"
            add_match(le_id, bt, "MANUAL", 0, 0, resolved)

    return {
        "currencies": currencies, "fx_rates": fx_rates, "counterparties": counterparties,
        "bank_accounts": accounts, "staff": staff, "ledger_entries": ledger,
        "bank_transactions": [tuple(b) for b in bank], "recon_matches": matches, "recon_breaks": breaks,
    }


def run_sql_file(cur, path: Path) -> None:
    text = "\n".join(line for line in path.read_text().splitlines() if not line.strip().startswith("--"))
    for stmt in (s.strip() for s in text.split(";")):
        if stmt:
            cur.execute(stmt)


def main() -> None:
    s = settings()
    conn = pymysql.connect(host=s.mysql_host, port=s.mysql_port, user=s.admin_user, password=s.admin_password,
                           unix_socket=os.environ.get("MYSQL_UNIX_SOCKET") or None, charset="utf8mb4", autocommit=False)
    cur = conn.cursor()
    print("Creating schema ...")
    run_sql_file(cur, ROOT / "db" / "schema.sql")
    cur.execute("USE payrecon")

    data = generate()
    for table in ["currencies", "fx_rates", "counterparties", "bank_accounts", "staff",
                  "ledger_entries", "bank_transactions", "recon_matches", "recon_breaks"]:
        rows = data[table]
        placeholders = ",".join(["%s"] * len(rows[0]))
        for i in range(0, len(rows), 2000):
            cur.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows[i:i + 2000])
        print(f"  {table:<18} {len(rows):>7,} rows")
    conn.commit()

    print("Creating the read-only assistant user ...")
    security = (ROOT / "db" / "security.sql").read_text()
    user = s.assistant_user
    if not re.fullmatch(r"[A-Za-z0-9_]+", user):
        raise SystemExit("ASSISTANT_DB_USER may contain only letters, digits and underscores")
    text = "\n".join(line for line in security.splitlines() if not line.strip().startswith("--"))
    for stmt in (x.strip() for x in text.split(";")):
        if stmt:
            sql = stmt.replace("{user}", user)
            if "%s" in sql:  # statements that take the password as a bound parameter
                cur.execute(sql.replace("@'%'", "@'%%'"), (s.assistant_password,))
            else:
                cur.execute(sql)
    conn.commit()
    conn.close()
    print("Done. Snapshot date of the data:", SNAPSHOT)


if __name__ == "__main__":
    main()
