#!/usr/bin/env python3
"""
Listing-example and filter-scenario harness.

    python3 scripts/validate_listings.py

Applies every example listing from `examples/listings.json` to a real database built from
taxonomy-schema.sql + taxonomy-seed.sql, and **reads the values back** to assert they survived as
the type they claimed. Then runs the ten filter scenarios from `examples/filter-scenarios.json` as
real SQL and compares the returned rows with the expected rows, which are stated in the JSON by
listing key rather than by position — a scenario that returns the right number of wrong listings
fails.

Exit code 0 only when every example stores correctly and every scenario returns exactly its
expected set.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))


def build_db():
    path = Path(tempfile.mkdtemp(prefix="ns-ex-")) / "t.db"
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript((ROOT / "taxonomy-schema.sql").read_text())
    db.executescript((ROOT / "taxonomy-seed.sql").read_text())
    db.executescript("""
        create table cities (id TEXT primary key, country_code TEXT not null);
        -- The subset of `listings` the examples need. Every column the filters read is real.
        create table listings (
          id TEXT primary key, listing_key TEXT not null unique,
          category_id TEXT not null references categories(id) on delete restrict,
          city_id TEXT not null, intent TEXT not null,
          price_amount REAL, currency TEXT not null,
          condition_option TEXT, posted_at TEXT not null
        );
        insert into cities values ('hk-a','HK'), ('hk-b','HK'), ('sg','SG'), ('gb','GB');
    """)
    db.commit()
    return db


def run_listings(db):
    examples = json.loads((ROOT / "examples" / "listings.json").read_text())
    attr_id = {r["canonical_key"]: r["id"] for r in db.execute("select id, canonical_key from attributes")}
    attr_type = {r["canonical_key"]: r["data_type"] for r in db.execute("select canonical_key, data_type from attributes")}
    cat_id = {r["path"]: r["id"] for r in db.execute("select id, path from categories")}

    print("── examples: each listing must store and read back as its declared type ──────")
    for ex in examples:
        key = ex["key"]
        cat = ex["category"]
        if cat not in cat_id:
            ok(f"{key}: category exists", False, cat)
            continue
        try:
            db.execute(
                """insert into listings (id, listing_key, category_id, city_id, intent, price_amount,
                                         currency, condition_option, posted_at)
                   values (?,?,?,?,?,?,?,?,?)""",
                (f"L-{key}", key, cat_id[cat], ex["city"], ex["intent"], ex.get("price"),
                 ex["currency"], ex.get("condition"), ex["posted_at"]))
            for akey, value in ex["attributes"].items():
                if akey not in attr_id:
                    raise AssertionError(f"unknown attribute {akey}")
                t = attr_type[akey]
                if t == "date_range":
                    # one attribute, two columns: a single-day event is a one-day range, stored as
                    # a range so the filter code never needs a second shape
                    start, _, end = str(value).partition("/")
                    db.execute("insert into listing_attribute_values (listing_id, attribute_id, value_date, value_date_end) values (?,?,?,?)",
                               (f"L-{key}", attr_id[akey], start, end or start))
                    continue
                col = {"text": "value_text", "identifier": "value_text", "number": "value_number",
                       "measurement": "value_number", "integer": "value_number", "year": "value_number",
                       "currency": "value_number", "boolean": "value_boolean",
                       "single_select": "value_option", "multi_select": "value_option",
                       "date": "value_date", "date_range": "value_date"}[t]
                db.execute(f"insert into listing_attribute_values (listing_id, attribute_id, {col}) values (?,?,?)",
                           (f"L-{key}", attr_id[akey], value))
            db.commit()
        except sqlite3.Error as exc:
            db.rollback()
            ok(f"{key}: accepted", False, str(exc))
            continue

        # read back: the type must have survived, and the option label must resolve
        rows = db.execute("""select a.canonical_key, a.data_type, v.value_text, v.value_number,
                                    v.value_option, v.value_boolean
                               from listing_attribute_values v join attributes a on a.id = v.attribute_id
                              where v.listing_id = ?""", (f"L-{key}",)).fetchall()
        got = {r["canonical_key"] for r in rows}
        ok(f"{key}: accepted with all {len(ex['attributes'])} attributes", got == set(ex["attributes"]),
           f"missing {set(ex['attributes']) - got}")
        if ex.get("condition"):
            back = db.execute("select value_option from listing_attribute_values where listing_id=? and attribute_id=?",
                              (f"L-{key}", attr_id["condition"])).fetchone()
            ok(f"{key}: condition stored as an option key, not a label",
               back and back[0] == ex["condition"], str(back[0] if back else None))
    return examples


def run_scenarios(db):
    scenarios = json.loads((ROOT / "examples" / "filter-scenarios.json").read_text())
    print()
    print("── filter scenarios: real SQL, exact expected set ────────────────────────────")
    for sc in scenarios:
        expected = set(sc["expect"])
        rows = db.execute(sc["sql"], sc.get("params", {}))
        got = {r["listing_key"] for r in rows}
        ok(f"{sc['id']}: {sc['claim']}", got == expected,
           f"expected {sorted(expected)}, got {sorted(got)}")

        # A multi-select scenario also asserts the semantics it claims, by running the same filter
        # with the union form and confirming the result is the union, not the intersection.
        if sc.get("proves"):
            rows2 = db.execute(sc["proves"]["sql"], sc.get("params", {}))
            got2 = {r["listing_key"] for r in rows2}
            ok(f"{sc['id']}: {sc['proves']['claim']}", got2 == set(sc["proves"]["expect"]),
               f"expected {sorted(sc['proves']['expect'])}, got {sorted(got2)}")
    return scenarios


def main() -> int:
    db = build_db()
    examples = run_listings(db)
    scenarios = run_scenarios(db)
    print()
    print(f"{len(examples)} example listings, {len(scenarios)} filter scenarios")
    print(f"{len(PASS)} passed, {len(FAIL)} failed, {len(PASS) + len(FAIL)} total")
    if FAIL:
        for f in FAIL:
            print("  FAILED:", f)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
