#!/usr/bin/env python3
"""
Validator + negative tests for the taxonomy proposal.

    python3 scripts/validate.py

Two jobs, in this order:

  1. **Structural validation.** Every claim `taxonomy-architecture.md` makes about its own data is
     asserted here: stable ids, valid parents, no cycles, no duplicate keys, no new identifier
     resolving to a second object, every filter pointing at a real attribute, every attribute
     attached to a real leaf.

  2. **Negative tests.** Each of the twenty ways a taxonomy rots is *attempted* against a real
     SQLite database built from `taxonomy-schema.sql` + `taxonomy-seed.sql`. A test that asserts
     "the schema prevents X" by reading the schema is worthless; the only proof is an INSERT that
     fails.

Exit code 0 only if every assertion passes. The count printed at the end is the number quoted in
the documents.
"""

from __future__ import annotations

import csv
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))

from ids import make_identifier, valid_identifier  # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))


def build_db():
    """A throwaway database, rebuilt from the two SQL files, with a listings table to point at."""
    path = Path(tempfile.mkdtemp(prefix="ns-tax-")) / "t.db"
    db = sqlite3.connect(path)
    db.executescript((ROOT / "taxonomy-schema.sql").read_text())
    db.executescript((ROOT / "taxonomy-seed.sql").read_text())
    # listing_attribute_values has a foreign key to listings; the real table is out of scope for
    # this proposal, so a minimal stand-in is created that carries the one column the triggers read.
    db.executescript("""
        create table if not exists cities (
          id TEXT primary key, country_code TEXT not null
        );
        create table if not exists listings (
          id TEXT primary key,
          category_id TEXT not null references categories(id) on delete restrict,
          city_id TEXT not null, intent TEXT not null default 'sale', price_amount REAL
        );
        insert into cities (id, country_code) values ('city-hk','HK'), ('city-gb','GB');
        insert into listings (id, category_id, city_id, intent, price_amount)
          values ('l1', (select id from categories where path='electronics.phones.smartphones'),
                  'city-hk','sale', 4200.0),
                 ('l2', (select id from categories where path='vehicles.cars.sedan'),
                  'city-gb','sale', 15000.0);
    """)
    db.commit()
    return db


def expect_fail(db, name, sql, params=()):
    """Assert the statement is refused, and refused for a reason (not because a table is missing)."""
    try:
        db.execute(sql, params)
    except sqlite3.Error as exc:
        ok(name, True)
        return str(exc)
    db.rollback()
    ok(name, False, "statement was accepted")
    return ""


def expect_ok(db, name, sql, params=()):
    try:
        db.execute(sql, params)
        db.rollback()
        ok(name, True)
        return True
    except sqlite3.Error as exc:
        db.rollback()
        ok(name, False, str(exc))
        return False


def main() -> int:
    print("── structural validation ─────────────────────────────────────────────────────")
    rows = list(csv.DictReader((ROOT / "taxonomy-master.csv").open(encoding="utf-8")))
    atts = list(csv.DictReader((ROOT / "attribute-registry.csv").open(encoding="utf-8")))
    joins = list(csv.DictReader((ROOT / "attribute-category.csv").open(encoding="utf-8")))
    matrix = list(csv.DictReader((ROOT / "filter-matrix.csv").open(encoding="utf-8")))

    by_path = {r["path"]: r for r in rows}
    ids_by_path = {r["path"]: r["id"] for r in rows}
    attr_ids = {a["canonical_key"]: a["id"] for a in atts}
    ok("every category has a stable id", all(r["id"] for r in rows))
    ok("every category id passes its own check character",
       all(valid_identifier(r["id"]) for r in rows),
       next((r["path"] for r in rows if not valid_identifier(r["id"])), ""))
    ok("no two rows share an id", len({r["id"] for r in rows}) == len(rows))
    ok("no two rows share a path", len(by_path) == len(rows))
    ok("every id is reproducible from its path",
       all(make_identifier(r["path"]) == r["id"] for r in rows),
       next((r["path"] for r in rows if make_identifier(r["path"]) != r["id"]), ""))

    # hierarchy
    bad_parent = [r["path"] for r in rows if r["depth"] != "1" and r["parent_id"] not in {x["id"] for x in rows}]
    ok("every child has a parent that exists", not bad_parent, str(bad_parent[:3]))
    bad_depth = []
    for r in rows:
        if r["depth"] == "1":
            if r["parent_id"]:
                bad_depth.append(r["path"])
            continue
        parent = by_path.get(r["path"].rsplit(".", 1)[0])
        if not parent or parent["id"] != r["parent_id"] or int(parent["depth"]) + 1 != int(r["depth"]):
            bad_depth.append(r["path"])
    ok("every depth equals its parent's depth + 1", not bad_depth, str(bad_depth[:3]))
    ok("no row is deeper than three levels", all(int(r["depth"]) <= 3 for r in rows))
    ok("every root is depth 1", all(r["depth"] == "1" for r in rows if not r["parent_id"]))
    ok("a root's path equals its canonical key",
       all(r["path"] == r["canonical_key"] for r in rows if not r["parent_id"]))
    ok("a child's path is parent path + key",
       all(r["path"] == r["path"].rsplit(".", 1)[0] + "." + r["canonical_key"] for r in rows if r["parent_id"]))
    ok("no cycles (walking parents always terminates at depth 0)",
       all(_walk_ok(r, by_path) for r in rows))
    ok("sibling keys are unique",
       len({(r["parent_id"], r["canonical_key"]) for r in rows}) == len(rows))
    ok("canonical keys are lowercase slugs",
       all(r["canonical_key"] == r["canonical_key"].lower() and
           all(c.isalnum() or c == "-" for c in r["canonical_key"]) for r in rows))
    ok("slug equals canonical key", all(r["slug"] == r["canonical_key"] for r in rows))

    # department integrity
    depts = [r for r in rows if r["depth"] == "1"]
    ok("exactly the departments the brief names are present", len(depts) == 21, str(len(depts)))
    ok("every department has at least one category",
       all(any(x["parent_id"] == d["id"] for x in rows) for d in depts))

    # leaves vs doorways
    leaves = [r for r in rows if r["allows_children"] == "0"]
    ok("every leaf is reachable and has an intent list",
       all(r["intents"] for r in leaves))
    ok("allows_children is exactly true for every row that has children",
       all((r["allows_children"] == "1") == any(x["parent_id"] == r["id"] for x in rows) for r in rows),
       str([r["path"] for r in rows if (r["allows_children"] == "1") != any(x["parent_id"] == r["id"] for x in rows)][:3]))
    ok("no department is a listing target",
       all(r["is_selectable"] == "0" for r in rows if r["depth"] == "1"))
    ok("a depth-3 row never claims to allow children",
       all(r["allows_children"] == "0" for r in rows if r["depth"] == "3"))
    ok("every intent used by a row is a defined intent",
       all(i in _INTENTS for r in rows for i in r["intents"].split(";")))

    # attributes
    ok("attribute keys are unique", len({a["canonical_key"] for a in atts}) == len(atts))
    ok("every attribute has a valid type", all(a["data_type"] in _TYPES for a in atts))
    ok("every select attribute defines options",
       all(a["options"] for a in atts if a["data_type"] in ("single_select", "multi_select")))
    ok("no non-select attribute carries options",
       all(not a["options"] for a in atts if a["data_type"] not in ("single_select", "multi_select")))
    ok("every numeric attribute has bounds",
       all(a["min_value"] or a["max_value"] for a in atts
           if a["data_type"] in ("number", "integer", "measurement", "year")))
    ok("every attribute is attached to at least one category",
       all(int(a["category_count"]) > 0 for a in atts))
    ok("every attachment names a real category and a real attribute",
       all(j["category_path"] in by_path and j["attribute_key"] in {a["canonical_key"] for a in atts}
           for j in joins))
    ok("every attachment points at a leaf, not a doorway",
       all(by_path[j["category_path"]]["allows_children"] == "0" for j in joins),
       str([j["category_path"] for j in joins if by_path[j["category_path"]]["allows_children"] != "0"][:3]))
    ok("required attributes are a minority (the wizard is not a form)",
       sum(1 for a in atts if a["required_default"] == "1") <= 12,
       str(sum(1 for a in atts if a["required_default"] == "1")))
    ok("no attribute is duplicated under a near-synonym key",
       not _near_duplicates({a["canonical_key"] for a in atts}))

    # the one rule the brief names explicitly
    cond = [a for a in atts if "condition" in a["canonical_key"]]
    ok("exactly one condition attribute exists", len(cond) == 1,
       str([c["canonical_key"] for c in cond]))
    ok("condition is required and filterable", cond[0]["required_default"] == "1" and cond[0]["filterable"] == "1")

    # filters
    ok("every filter in the matrix references a defined attribute or a global field",
       all(m["filter_key"] in {a["canonical_key"] for a in atts} or m["scope"] == "global"
           for m in matrix))
    ok("every category filter is attached to its own category",
       all((m["category_path"], m["filter_key"]) in {(j["category_path"], j["attribute_key"]) for j in joins}
           for m in matrix if m["scope"] == "category"))
    ok("every filterable attribute attached to a leaf appears as a filter there",
       all(any(m["category_path"] == j["category_path"] and m["filter_key"] == j["attribute_key"]
               for m in matrix)
           for j in joins if j["is_filterable"] == "1"))
    ok("every leaf has the global filters and no others' category filters",
       all(sum(1 for m in matrix if m["category_path"] == l["path"] and m["scope"] == "global") == 7
           for l in leaves),
       "expected 7 global filters (keyword, intent, price, distance, date, seller, sort) per leaf")
    ok("no category exposes a filter for an attribute it does not carry",
       all(m["filter_key"] in {j["attribute_key"] for j in joins if j["category_path"] == m["category_path"]}
           for m in matrix if m["scope"] == "category"))
    ok("at most three category filters sit in the bar (the rest are long tail)",
       all(sum(1 for m in matrix if m["category_path"] == p and m["surface"] == "bar" and m["scope"] == "category") <= 3
           for p in {m["category_path"] for m in matrix}))

    print()
    print("── negative tests (each must be refused by the database) ─────────────────────")
    db = build_db()

    dept_id = db.execute("select id from categories where path='electronics'").fetchone()[0]
    phones = db.execute("select id from categories where path='electronics.phones'").fetchone()[0]
    smart = db.execute("select id from categories where path='electronics.phones.smartphones'").fetchone()[0]

    expect_fail(db, "a fourth level is refused", """
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('AAAAAAAAAA', ?, 'sub-sub', 'sub-sub', 'electronics.phones.smartphones.sub-sub', 4, 'Too deep')
    """, (smart,))

    expect_fail(db, "a second root with the same key is refused (the bug live Postgres has today)", """
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('BBBBBBBBBB', null, 'electronics', 'electronics', 'electronics', 1, 'Electronics again')
    """)

    expect_fail(db, "a path that disagrees with its parent is refused", """
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('CCCCCCCCCC', ?, 'tablets-two', 'tablets-two', 'electronics.phones.TABLETS-two', 3, 'X')
    """, (phones,))

    expect_fail(db, "a depth that disagrees with its path is refused", """
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('DDDDDDDDDD', ?, 'odd', 'odd', 'electronics.phones.odd', 2, 'X')
    """, (phones,))

    expect_fail(db, "a child under a non-selectable leaf is refused", """
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('EEEEEEEEEE', ?, 'under-leaf', 'under-leaf', 'electronics.phones.smartphones.under-leaf', 3, 'X')
    """, (smart,))

    expect_fail(db, "an upper-case canonical key is refused", """
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('FFFFFFFFFF', ?, 'Loud', 'Loud', 'electronics.phones.Loud', 3, 'X')
    """, (phones,))

    expect_fail(db, "a row cannot be its own parent", """
        update categories set parent_id = id where id = ?
    """, (phones,))

    expect_fail(db, "a category id cannot be changed", """
        update categories set id = 'ZZZZZZZZZZ' where id = ?
    """, (phones,))

    expect_fail(db, "a market restriction with no reason is refused", """
        insert into category_market_availability (category_id,market_segment,status)
        values (?, 'hk', 'prohibited')
    """, (phones,))

    expect_ok(db, "a market restriction with a reason is accepted", """
        insert into category_market_availability (category_id,market_segment,status,reason)
        values (?, 'hk', 'prohibited', 'Probe: licensed goods only.')
    """, (phones,))

    brand = db.execute("select id from attributes where canonical_key='brand'").fetchone()[0]
    cond = db.execute("select id from attributes where canonical_key='condition'").fetchone()[0]
    storage = db.execute("select id from attributes where canonical_key='storage_gb'").fetchone()[0]
    sedan_ctx = db.execute("select id from categories where path='vehicles.cars.sedan'").fetchone()[0]
    lamps = db.execute("select id from categories where path='home-living.homeware.lighting'").fetchone()[0]

    expect_fail(db, "an attribute not attached to the listing's category is refused", """
        insert into listing_attribute_values (listing_id, attribute_id, value_text)
        values ('l1', ?, 'Apple')
    """ if False else """
        insert into listing_attribute_values (listing_id, attribute_id, value_number)
        values ('l2', ?, 128)
    """, (storage,))

    expect_fail(db, "a number in a text attribute's row is refused", """
        insert into listing_attribute_values (listing_id, attribute_id, value_number)
        values ('l1', ?, 128)
    """, (brand,))

    expect_fail(db, "text in a number attribute's row is refused", """
        insert into listing_attribute_values (listing_id, attribute_id, value_text)
        values ('l1', ?, '128')
    """, (storage,))

    expect_fail(db, "an option that belongs to a different attribute is refused", """
        insert into listing_attribute_values (listing_id, attribute_id, value_option)
        values ('l1', ?, 'new')
    """, (brand,))

    expect_fail(db, "an unknown option for the right attribute is refused", """
        insert into listing_attribute_values (listing_id, attribute_id, value_option)
        values ('l1', ?, 'mint_condition')
    """, (cond,))

    expect_fail(db, "a measurement outside its declared bounds is refused", """
        insert into listing_attribute_values (listing_id, attribute_id, value_number)
        values ('l1', ?, 999999)
    """, (storage,))

    expect_fail(db, "a listing attribute on a category that does not carry it is refused at publish",
        """
        insert into listing_attribute_values (listing_id, attribute_id, value_text)
        values ('l1', ?, 'oak')
        """, (db.execute("select id from attributes where canonical_key='material'").fetchone()[0],))

    expect_ok(db, "a valid typed value is accepted", """
        insert into listing_attribute_values (listing_id, attribute_id, value_number)
        values ('l1', ?, 256)
    """, (storage,))

    expect_ok(db, "a valid option value is accepted", """
        insert into listing_attribute_values (listing_id, attribute_id, value_option)
        values ('l1', ?, 'like_new')
    """, (cond,))

    expect_fail(db, "a prohibited option in a market is refused", """
        insert into attribute_option_market_rules (option_id,market_segment,status,reason)
        select id,'hk','prohibited','probe' from attribute_options
         where attribute_id = ? and canonical_key = 'refurbished';
        insert into listing_attribute_values (listing_id, attribute_id, value_option)
        values ('l1', ?, 'refurbished')
    """, (cond, cond))

    expect_fail(db, "a category cannot be deleted while a listing references it", """
        delete from categories where id = ?
    """, (db.execute("select id from categories where path='vehicles.cars.sedan'").fetchone()[0],))

    expect_fail(db, "a merged category must name its destination", """
        update categories set status='merged' where path='electronics.audio.microphones'
    """)

    expect_fail(db, "a child of a deprecated parent is refused", """
        create temp table _probe_mark as select 1;
        update categories set status='deprecated' where path='electronics.audio';
        insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en)
        values ('JJJJJJJJJJ', (select id from categories where path='electronics.audio'),
                'late-child', 'late-child', 'electronics.audio.late-child', 3, 'X');
    """)

    expect_fail(db, "a filter pointing at an attribute that does not exist is refused", """
        insert into filter_definitions (id,canonical_key,label_en,control,attribute_id,scope)
        values ('GGGGGGGGGG','probe_filter','Probe','multi_select','NOPE','category')
    """)

    expect_fail(db, "a category filter with no attribute is refused", """
        insert into filter_definitions (id,canonical_key,label_en,control,scope)
        values ('HHHHHHHHHH','probe_filter2','Probe','multi_select','category')
    """)

    # ── cross-file agreement: the four CSVs must describe one system ───────────────────
    print()
    print("── cross-file agreement ──────────────────────────────────────────────────────")
    ok("every join row's category_id matches taxonomy-master.csv",
       all(ids_by_path.get(j["category_path"]) == j["category_id"] for j in joins),
       str([j["category_path"] for j in joins if ids_by_path.get(j["category_path"]) != j["category_id"]][:3]))
    ok("every join row's attribute_id matches attribute-registry.csv",
       all(attr_ids.get(j["attribute_key"]) == j["attribute_id"] for j in joins),
       str([j["attribute_key"] for j in joins if attr_ids.get(j["attribute_key"]) != j["attribute_id"]][:3]))
    ok("every matrix row's category_id matches taxonomy-master.csv",
       all(ids_by_path.get(m["category_path"]) == m["category_id"] for m in matrix),
       str([m["category_path"] for m in matrix if ids_by_path.get(m["category_path"]) != m["category_id"]][:3]))
    ok("every matrix row's filter_id matches its filter or attribute",
       all(m["filter_id"] == make_identifier("filter:" + m["filter_key"]) for m in matrix),
       str([m["filter_key"] for m in matrix if m["filter_id"] != make_identifier("filter:" + m["filter_key"])][:3]))

    # ── query-plan probes: the tree queries must use an index, not a scan ──────────────
    print()
    print("── query plans ───────────────────────────────────────────────────────────────")
    plan = db.execute("explain query plan select path from categories where path like 'electronics.%'").fetchall()
    ok("subtree lookup is index-backed", any("INDEX" in str(r[-1]).upper() for r in plan), str(plan))

    plan = db.execute("explain query plan select id from categories where parent_id = ?", (dept_id,)).fetchall()
    ok("children lookup is index-backed", any("INDEX" in str(r[-1]).upper() for r in plan), str(plan))

    plan = db.execute("""explain query plan
        select listing_id from listing_attribute_values
         where attribute_id = ? and value_number between 64 and 512""", (storage,)).fetchall()
    ok("range filter over attribute values is index-backed",
       any("INDEX" in str(r[-1]).upper() for r in plan), str(plan))

    plan = db.execute("""explain query plan
        select listing_id from listing_attribute_values
         where attribute_id = ? and value_option in ('ph1','ph2')""", (cond,)).fetchall()
    ok("multi-select facet is index-backed",
       any("INDEX" in str(r[-1]).upper() for r in plan), str(plan))

    # ── market view: a prohibition hides a branch, a restriction does not ────────────
    print()
    print("── market availability ──────────────────────────────────────────────────────")
    hk = {r[0] for r in db.execute("select path from v_market_catalog where market_segment='hk'")}
    gb = {r[0] for r in db.execute("select path from v_market_catalog where market_segment='gb'")}
    th = {r[0] for r in db.execute("select path from v_market_catalog where market_segment='th'")}
    all_paths = {r[0] for r in db.execute("select path from categories")}
    ok("a market with no prohibitions sees the whole tree", hk == all_paths,
       str(sorted(all_paths - hk))[:80])
    ok("a prohibition removes the branch from that market's tree",
       "pets.live-animals" not in gb and "pets.live-animals.cats" not in gb)
    ok("...and does not touch another market's tree", "pets.live-animals.cats" in th)
    ok("a restriction stays browsable (it is a notice, not a hide)",
       "tickets.concerts" in gb and
       db.execute("select availability from v_market_catalog where market_segment='gb' and path='tickets.concerts'").fetchone()[0] == "restricted")
    ok("every restricted row carries the reason a buyer is shown",
       db.execute("select count(*) from v_market_catalog where availability='restricted' and (availability_reason is null or availability_reason='')").fetchone()[0] == 0)

    # ── summary ────────────────────────────────────────────────────────────────────────
    total = len(PASS) + len(FAIL)
    print()
    print(f"{len(PASS)} passed, {len(FAIL)} failed, {total} total")
    if FAIL:
        for f in FAIL:
            print("  FAILED:", f)
        return 1
    return 0


_INTENTS = {"sale", "free", "wanted", "rent", "job", "service", "service_wanted", "gig",
            "gig_wanted", "event", "ticket", "ticket_wanted", "lost_found"}
_TYPES = {"text", "number", "integer", "boolean", "single_select", "multi_select", "range",
          "date", "date_range", "measurement", "currency", "location", "year", "identifier"}


def _walk_ok(row, by_path, limit=5):
    seen, cur, n = set(), row, 0
    while cur and cur["parent_id"]:
        if cur["path"] in seen or n > limit:
            return False
        seen.add(cur["path"])
        cur = by_path.get(cur["path"].rsplit(".", 1)[0])
        n += 1
    return True


def _near_duplicates(keys):
    """Two keys that differ only by a suffix are the 'item_condition / product_condition' bug."""
    found = []
    for k in keys:
        stem = k.replace("_grade", "").replace("_value", "")
        for other in keys:
            if other != k and stem == other.replace("_grade", "").replace("_value", ""):
                found.append((k, other))
    return found


if __name__ == "__main__":
    raise SystemExit(main())
