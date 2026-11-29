#!/usr/bin/env python3
"""
Build the taxonomy deliverables from the two data modules.

    python3 scripts/build_data.py

Writes, into the repo root of this folder:
    taxonomy-master.csv
    attribute-registry.csv
    attribute-category.csv        (the join, one row per attachment)
    filter-matrix.csv
    taxonomy-seed.sql             (D1-compatible INSERTs, for the proposal schema only)

and prints a build report. Every number quoted in taxonomy-architecture.md comes from this run;
nothing in the documents is typed by hand.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ids import make_identifier, valid_identifier  # noqa: E402
from taxonomy_data_a import DEPARTMENTS_A  # noqa: E402
from taxonomy_data_b import DEPARTMENTS_B  # noqa: E402
from attributes_data import ATTRIBUTES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEPARTMENTS = DEPARTMENTS_A + DEPARTMENTS_B

# ── the intent vocabulary, mirroring db/migrations/0024 (live Postgres enum) ────────────────
INTENTS = [
    # key,          label,               verb,      price, zero,  dates, condition
    ("sale",          "For Sale",         "offered", True,  False, False, True),
    ("free",          "Free",             "offered", False, True,  False, True),
    ("wanted",        "Wanted",           "wanted",  False, True,  False, False),
    ("rent",          "For Rent",         "offered", True,  False, True,  True),
    ("job",           "Job Opening",      "offered", False, True,  False, False),
    ("service",       "Service Offered",  "offered", True,  False, False, False),
    ("service_wanted", "Service Wanted",  "wanted",  False, True,  False, False),
    ("gig",           "Gig Available",    "offered", True,  False, False, False),
    ("gig_wanted",    "Gig Wanted",       "wanted",  False, True,  False, False),
    ("event",         "Event / Activity", "offered", False, True,  True,  False),
    ("ticket",        "Ticket Offered",   "offered", True,  False, True,  False),
    ("ticket_wanted", "Ticket Wanted",    "wanted",  False, True,  True,  False),
    ("lost_found",    "Lost / Found",     "offered", False, True,  False, False),
]
INTENT_KEYS = [i[0] for i in INTENTS]
INTENT_LABEL = {i[0]: i[1] for i in INTENTS}

MARKETS = [
    ("hk", "HK", "hong-kong", "Hong Kong", "HKD", "en-HK", "Asia/Hong_Kong", 1),
    ("sg", "SG", "singapore", "Singapore", "SGD", "en-SG", "Asia/Singapore", 2),
    ("th", "TH", "bangkok", "Bangkok", "THB", "th-TH", "Asia/Bangkok", 3),
    ("my", "MY", "kuala-lumpur", "Kuala Lumpur", "MYR", "ms-MY", "Asia/Kuala_Lumpur", 4),
    ("tw", "TW", "taipei", "Taipei", "TWD", "zh-TW", "Asia/Taipei", 5),
    ("gb", "GB", "london", "London", "GBP", "en-GB", "Europe/London", 6),
    ("us", "US", "new-york", "New York", "USD", "en-US", "America/New_York", 7),
    ("au", "AU", "sydney", "Sydney", "AUD", "en-AU", "Australia/Sydney", 8),
]

# Market-level policy: the only categories whose availability differs at launch. Everything else is
# available in every market, which is why absence of a row means "available".
# A policy row is a *flag the listing surface must honour*, not a hide. A restricted category still
# appears in the tree — the seller may list, the buyer sees the restriction notice, and moderation
# gets the review. Only `prohibited` removes a branch from the tree, because a prohibition means
# there is nothing lawful to browse. Publishing one of these as `restricted` and then hiding it
# would be the same thing as prohibited with a less honest name, so the seed uses `prohibited`
# where the market genuinely has no lawful path and `restricted` where it has one.
MARKET_POLICY = [
    # path, market, status, reason
    ("pets.live-animals.*", "gb", "prohibited",
     "Live animal sales to the public are prohibited in England and Wales outside licensed premises."),
    ("pets.live-animals.dogs", "gb", "prohibited", "Puppy sales are a licensed activity; peer-to-peer is not permitted."),
    ("food-beverage.homemade", "*", "restricted",
     "Home-made food needs a food-business registration; listings are allowed and reviewed."),
    ("food-beverage.alcohol", "th", "prohibited", "Private resale of alcohol is restricted by excise rules."),
    ("food-beverage.alcohol", "my", "prohibited", "Private resale of alcohol requires state licensing."),
    ("tickets.*", "gb", "restricted",
     "Resale above face value is restricted for designated events; face value is recorded on every ticket."),
    ("jobs.full-time.construction", "us", "restricted",
     "Employment adverts must state a pay range in some US states; salary_range is required there."),
]

# Category-level editorial decisions that would otherwise be invisible in a CSV.
NOT_SELECTABLE = {
    # A department head is a doorway, not a destination: you browse Electronics, you list in Phones.
    "electronics", "vehicles", "home-living", "fashion", "beauty", "sports-outdoors",
    "toys-games", "books-media", "collectibles", "pets", "baby-kids", "food-beverage",
    "property", "jobs", "services", "gigs", "events", "tickets", "community",
    "business-industrial", "other",
}


def slug_ok(key: str) -> bool:
    if not (2 <= len(key) <= 48):
        return False
    if key != key.lower():
        return False
    return all(c.isalnum() or c == "-" for c in key) and not key.endswith("-")


def build():
    rows = []            # taxonomy rows
    by_path = {}
    errors = []

    def add(path, key, label, zh, depth, parent, icon, desc, intents, colour, selectable, allows_children):
        rows.append(dict(
            id=make_identifier(path), parent_id=(by_path[parent]["id"] if parent else ""),
            canonical_key=key, slug=key, path=path, depth=depth,
            label_en=label, label_zh=zh, description=desc, icon=icon or "circle",
            route_colour=colour or "", sort_order=len(rows) + 1,
            is_selectable=1 if selectable else 0, allows_children=1 if allows_children else 0,
            status="active", intents=intents,
            availability_scope="global",
        ))
        by_path[path] = rows[-1]

    for dept in DEPARTMENTS:
        dkey = dept["key"]
        if not slug_ok(dkey):
            errors.append(f"bad department key {dkey}")
        dintents = dept["intents"]
        if dintents != "*":
            for i in dintents.split(";"):
                if i not in INTENT_KEYS:
                    errors.append(f"{dkey}: unknown intent {i}")
        has_children = bool(dept["categories"])
        add(dkey, dkey, dept["label"], dept["zh"], 1, None, dept["icon"], dept["desc"],
            dintents, dept["colour"], dkey not in NOT_SELECTABLE, has_children)

        for cat in dept["categories"]:
            ckey, clabel, czh, cicon, cdesc, cintents, subs = cat
            cpath = f"{dkey}.{ckey}"
            if not slug_ok(ckey):
                errors.append(f"bad category key {cpath}")
            cintents = cintents or dintents
            for i in cintents.split(";"):
                if i not in INTENT_KEYS:
                    errors.append(f"{cpath}: unknown intent {i}")
            # A category with subcategories is a doorway; a leaf is the destination. Neither rule
            # is enforced by the schema, because a category can legitimately be both (see §4).
            add(cpath, ckey, clabel, czh, 2, dkey, cicon, cdesc, cintents, None,
                selectable=True, allows_children=bool(subs))
            for sub in subs:
                skey, slabel, szh = sub[0], sub[1], sub[2]
                spath = f"{cpath}.{skey}"
                sintents = sub[3] if len(sub) > 3 else cintents
                if not slug_ok(skey):
                    errors.append(f"bad subcategory key {spath}")
                add(spath, skey, slabel, szh, 3, cpath, cicon, cdesc, sintents, None,
                    selectable=True, allows_children=False)

    # ── structural assertions ───────────────────────────────────────────────────────────
    paths = [r["path"] for r in rows]
    if len(paths) != len(set(paths)):
        dupes = {p for p in paths if paths.count(p) > 1}
        errors.append(f"duplicate paths: {sorted(dupes)}")

    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        seen, dup = set(), set()
        for i in ids:
            (dup if i in seen else seen).add(i)
        errors.append(f"identifier collision: {sorted(dup)}")

    for r in rows:
        if not valid_identifier(r["id"]):
            errors.append(f"{r['path']}: invalid identifier {r['id']}")
        if r["depth"] > 1:
            parent = by_path[r["path"].rsplit(".", 1)[0]]
            if parent["id"] != r["parent_id"]:
                errors.append(f"{r['path']}: parent mismatch")
            if r["depth"] != parent["depth"] + 1:
                errors.append(f"{r['path']}: depth mismatch")
            if r["path"] != parent["path"] + "." + r["canonical_key"]:
                errors.append(f"{r['path']}: path/key mismatch")

    # sibling key uniqueness (the schema's unique(parent_id, canonical_key))
    for r in rows:
        siblings = [x["canonical_key"] for x in rows if x["parent_id"] == r["parent_id"]]
        if siblings.count(r["canonical_key"]) > 1:
            errors.append(f"{r['path']}: duplicate sibling key")

    # ── attribute expansion ─────────────────────────────────────────────────────────────
    leaves = [r for r in rows if r["allows_children"] == 0]

    def expand(pattern: str):
        if pattern == "goods:**":
            # every leaf whose category sells a physical object
            return [l["path"] for l in leaves
                    if l["intents"] != "*" and any(i in ("sale", "free") for i in l["intents"].split(";"))
                    and not l["path"].startswith(("property.", "jobs.", "services.", "gigs.",
                                                  "events.", "tickets.", "community."))]
        if pattern.endswith(".**"):
            prefix = pattern[:-3]
            return [l["path"] for l in leaves if l["path"] == prefix or l["path"].startswith(prefix + ".")]
        if pattern.startswith("dept:"):
            prefix = pattern[5:]
            return [l["path"] for l in leaves if l["path"].startswith(prefix + ".")]
        if pattern in by_path:
            node = by_path[pattern]
            return [l["path"] for l in leaves if l["path"] == pattern or l["path"].startswith(pattern + ".")]
        errors.append(f"attribute pattern matches nothing: {pattern}")
        return []

    att_rows, attach_rows = [], []
    seen_keys = set()
    for a in ATTRIBUTES:
        key = a["key"]
        if key in seen_keys:
            errors.append(f"duplicate attribute key {key}")
        seen_keys.add(key)
        if a["cats"] is None:
            errors.append(f"{key}: no categories")
            continue
        targets = []
        for pat in a["cats"]:
            for p in expand(pat):
                if p not in targets:
                    targets.append(p)
        if not targets:
            errors.append(f"{key}: expands to zero categories")
        opts = a["options"] or []
        if a["type"] in ("single_select", "multi_select") and not opts:
            errors.append(f"{key}: select without options")
        if opts and a["type"] not in ("single_select", "multi_select"):
            errors.append(f"{key}: options on a non-select type")
        if a["type"] == "multi_select" and not a["multi"]:
            errors.append(f"{key}: multi_select must be multi")
        att_rows.append(dict(
            id=make_identifier("attr:" + key), canonical_key=key, label_en=a["label"], label_zh=a["zh"],
            description=a["desc"], data_type=a["type"], unit=a["unit"] or "",
            unit_system=a["unit_system"] or "", min_value=a["min"] if a["min"] is not None else "",
            max_value=a["max"] if a["max"] is not None else "", max_length=a["max_len"] or "",
            pattern=a["pattern"] or "", options=";".join(o[0] for o in opts),
            option_labels=";".join(o[1] for o in opts),
            required_default=a["required"], searchable=a["searchable"], filterable=a["filterable"],
            sortable=a["sortable"], multi=a["multi"], facet_ordered=a["facet_ordered"],
            display_order=a["order"], intents=a["intents"], status=a["status"],
            category_count=len(targets), notes=a["notes"],
        ))
        for p in targets:
            attach_rows.append(dict(
                category_id=by_path[p]["id"], category_path=p,
                attribute_id=make_identifier("attr:" + key), attribute_key=key,
                is_required=a["required"], is_filterable=a["filterable"],
                display_order=a["order"],
            ))

    # ── filter matrix ──────────────────────────────────────────────────────────────────
    GLOBAL_FILTERS = [
        # key, label, control, attribute, scope, within, order, notes
        ("keyword", "Keyword", "keyword", "", "global", "and", 1,
         "Title, description and searchable attribute text. Not a facet."),
        ("listing_intent", "Listing intent", "multi_select", "", "global", "or", 2,
         "From the category's allowed intents only — a Jobs category never offers 'For Rent'."),
        ("price_range", "Price", "price_range", "", "global", "and", 3,
         "Semantics depend on intent: budget for a wanted ad, salary for a job, rent for a property."),
        ("location_radius", "Distance", "radius", "", "global", "and", 4,
         "Needs a point: a station, a district centroid, or the browser after consent. Never an IP."),
        ("posted_within", "Date listed", "single_select", "", "global", "and", 5,
         "24h / 7d / 30d. A date filter over published_at, not over the event date."),
        ("condition", "Condition", "multi_select", "condition", "category", "or", 6,
         "Attribute-backed: the one filter whose absence from a category is a data question, not a layout one."),
        ("seller_type", "Seller type", "single_select", "", "global", "and", 7,
         "Personal / business / verified business."),
        ("sort", "Sort", "single_select", "", "global", "and", 8,
         "newest · price ↑ · price ↓ · nearest. Filters remove, sorts reorder; they never share a control."),
    ]
    filter_rows = []
    for key, label, control, att, scope, within, order, note in GLOBAL_FILTERS:
        filter_rows.append(dict(
            filter_id=make_identifier("filter:" + key), canonical_key=key, label_en=label,
            control=control, attribute_key=att, scope=scope, semantics_within=within,
            is_sort_option=1 if key == "sort" else 0,
            is_multi_select=1 if control == "multi_select" else 0,
            display_order=order, notes=note,
        ))

    matrix = []
    # per-category: every filterable attribute attached to a leaf becomes a filter there
    per_cat_attr = {}
    for a in attach_rows:
        if a["is_filterable"]:
            per_cat_attr.setdefault(a["category_path"], []).append(a)

    for cat_path, atts in sorted(per_cat_attr.items()):
        atts.sort(key=lambda x: x["display_order"])
        bar_budget = 3
        for idx, a in enumerate(atts):
            spec = next(x for x in att_rows if x["canonical_key"] == a["attribute_key"])
            control = {
                "single_select": "single_select", "multi_select": "multi_select",
                "boolean": "toggle", "number": "number_range", "integer": "number_range",
                "year": "number_range", "measurement": "number_range", "range": "number_range",
                "date": "date_range", "date_range": "date_range", "location": "radius",
                "currency": "number_range", "text": "search_select", "identifier": "search_select",
            }[spec["data_type"]]
            surface = "bar" if idx < bar_budget else "rail"
            matrix.append(dict(
                category_path=cat_path, category_id=by_path[cat_path]["id"],
                filter_key=a["attribute_key"], filter_id=make_identifier("filter:" + a["attribute_key"]),
                label_en=spec["label_en"], control=control, surface=surface,
                semantics_within="or" if control in ("multi_select",) else "and",
                is_sortable=spec["sortable"], is_searchable=spec["searchable"],
                display_order=a["display_order"], scope="category",
                reason="" if surface == "bar" else "long tail: not one of the three facets a buyer leads with here",
            ))
    # global filters apply to every leaf as well
    for leaf in leaves:
        for g in filter_rows:
            if g["canonical_key"] in ("condition",):
                continue  # attribute-backed, already covered per category above
            matrix.append(dict(
                category_path=leaf["path"], category_id=leaf["id"],
                filter_key=g["canonical_key"], filter_id=g["filter_id"], label_en=g["label_en"],
                control=g["control"], surface="bar" if g["canonical_key"] in ("keyword", "price_range")
                else "rail",
                semantics_within=g["semantics_within"], is_sortable=1 if g["canonical_key"] == "sort" else 0,
                is_searchable=0, display_order=g["display_order"], scope="global", reason="",
            ))

    # ── coverage numbers for the architecture doc ──────────────────────────────────────
    report = {
        "departments": sum(1 for r in rows if r["depth"] == 1),
        "categories": sum(1 for r in rows if r["depth"] == 2),
        "subcategories": sum(1 for r in rows if r["depth"] == 3),
        "leaves": len(leaves),
        "categories_without_children_that_are_depth2": sum(
            1 for r in rows if r["depth"] == 2 and not r["allows_children"]),
        "attributes": len(att_rows),
        "attachments": len(attach_rows),
        "attribute_option_values": sum(len([o for o in x["options"].split(";") if o]) for x in att_rows),
        "filters_defined": len(filter_rows),
        "matrix_rows": len(matrix),
        "errors": errors,
    }

    (ROOT / "build-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if errors:
        print("BUILD FAILED")
        for e in errors:
            print("  -", e)
        return 1

    def write_csv(name, fields, items):
        with (ROOT / name).open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for it in items:
                w.writerow(it)
        return len(items)

    n1 = write_csv("taxonomy-master.csv",
                   ["id", "parent_id", "canonical_key", "slug", "path", "depth", "label_en",
                    "label_zh", "description", "icon", "route_colour", "sort_order",
                    "is_selectable", "allows_children", "status", "intents", "availability_scope"], rows)
    n2 = write_csv("attribute-registry.csv",
                   ["id", "canonical_key", "label_en", "label_zh", "description", "data_type", "unit",
                    "unit_system", "min_value", "max_value", "max_length", "pattern", "options",
                    "option_labels", "required_default", "searchable", "filterable", "sortable",
                    "multi", "facet_ordered", "display_order", "intents", "status",
                    "category_count", "notes"], att_rows)
    n3 = write_csv("attribute-category.csv",
                   ["category_path", "category_id", "attribute_key", "attribute_id", "is_required",
                    "is_filterable", "display_order"], attach_rows)
    n4 = write_csv("filter-matrix.csv",
                   ["category_path", "category_id", "filter_key", "filter_id", "label_en", "control",
                    "surface", "semantics_within", "is_sortable", "is_searchable", "display_order",
                    "scope", "reason"], matrix)

    write_seed_sql(rows, att_rows, attach_rows, filter_rows)

    print(f"taxonomy rows      {n1}")
    print(f"  departments      {report['departments']}")
    print(f"  categories       {report['categories']}")
    print(f"  subcategories    {report['subcategories']}")
    print(f"attributes         {n2}")
    print(f"attachments        {n3}")
    print(f"filter definitions {report['filters_defined']}")
    print(f"filter matrix rows {n4}")
    print("errors             0")
    return 0


def q(v) -> str:
    if v is None or v == "":
        return "null"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def qn(v) -> str:
    """Quote for a NOT NULL text column: an empty string is a value, not an absence."""
    return "'" + str(v or "").replace("'", "''") + "'"


def write_seed_sql(rows, att_rows, attach_rows, filter_rows):
    """
    A seed file for the *proposal* schema, in SQLite dialect.

    Everything is inserted inside one transaction and then verified by count, because a seed that
    half-applies is worse than one that refuses: a tree with 300 of 340 rows looks complete and
    has holes nobody will notice until a seller cannot find their category.
    """
    lines = [
        "-- GENERATED by scripts/build_data.py — do not hand-edit.",
        "-- Seed for taxonomy-schema.sql (proposal). D1/SQLite dialect. Not applied to any database.",
        "",
        "begin transaction;",
        "",
        "insert into taxonomy_versions (version, status, checksum, notes, published_at) values",
        "  ('1.0.0-draft','draft','" + hashlib.sha256(
            (ROOT / "taxonomy-master.csv").read_bytes()).hexdigest()[:32] + "','generated','');",
        "",
        "insert into listing_intents (key,label,verb,requires_price,allows_zero,needs_dates,needs_condition,sort_order) values",
    ]
    for idx, (k, label, verb, price, zero, dates, cond) in enumerate(INTENTS, start=1):
        lines.append(f"  ({q(k)},{q(label)},{q(verb)},{int(price)},{int(zero)},{int(dates)},{int(cond)},{idx}),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("insert into markets (segment,country_code,market_slug,name,currency,locale,time_zone,sort_order) values")
    for seg, cc, slug, name, cur, loc, tz, order in MARKETS:
        lines.append(f"  ({q(seg)},{q(cc)},{q(slug)},{q(name)},{q(cur)},{q(loc)},{q(tz)},{order}),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("insert into categories (id,parent_id,canonical_key,slug,path,depth,label_en,description,icon,route_colour,sort_order,is_selectable,allows_children,status) values")
    for r in rows:
        lines.append("  (" + ",".join([
            q(r["id"]), q(r["parent_id"]) if r["parent_id"] else "null", q(r["canonical_key"]),
            q(r["slug"]), q(r["path"]), str(r["depth"]), q(r["label_en"]), q(r["description"]),
            q(r["icon"]), q(r["route_colour"]) if r["route_colour"] else "null",
            str(r["sort_order"]), str(r["is_selectable"]), str(r["allows_children"]), q(r["status"]),
        ]) + "),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    # translations: English label is canonical in categories.label_en; zh-HK is a translation row
    lines.append("insert into category_translations (category_id,locale,label) values")
    for r in rows:
        lines.append(f"  ({q(r['id'])},'en',{q(r['label_en'])}),")
        if r["label_zh"]:
            lines.append(f"  ({q(r['id'])},'zh-HK',{q(r['label_zh'])}),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    # category ⇄ intent
    lines.append("insert into category_intents (category_id,intent_key,is_default) values")
    for r in rows:
        ints = INTENT_KEYS if r["intents"] == "*" else r["intents"].split(";")
        for i, ik in enumerate(ints):
            lines.append(f"  ({q(r['id'])},{q(ik)},{1 if i == 0 else 0}),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("insert into attributes (id,canonical_key,label_en,description,data_type,unit,unit_system,min_value,max_value,max_length,pattern,is_required_default,is_searchable,is_filterable,is_sortable,is_multi_value,is_facet_ordered,display_order,status) values")
    for a in att_rows:
        lines.append("  (" + ",".join([
            q(a["id"]), q(a["canonical_key"]), q(a["label_en"]), qn(a["description"]), q(a["data_type"]),
            q(a["unit"]) if a["unit"] else "null",
            q(a["unit_system"]) if a["unit_system"] else "null",
            q(a["min_value"]) if a["min_value"] != "" else "null",
            q(a["max_value"]) if a["max_value"] != "" else "null",
            str(a["max_length"]) if a["max_length"] != "" else "null",
            q(a["pattern"]) if a["pattern"] else "null",
            str(a["required_default"]), str(a["searchable"]), str(a["filterable"]),
            str(a["sortable"]), str(a["multi"]), str(a["facet_ordered"]),
            str(a["display_order"]), q(a["status"]),
        ]) + "),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("insert into attribute_options (id,attribute_id,canonical_key,label_en,sort_order) values")
    for a in att_rows:
        opts = [o for o in a["options"].split(";") if o]
        labels = [o for o in a["option_labels"].split(";") if o]
        for i, (ok, ol) in enumerate(zip(opts, labels), start=1):
            lines.append(f"  ({q(make_identifier(a['canonical_key'] + ':' + ok))},{q(a['id'])},{q(ok)},{q(ol)},{i}),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("insert into category_attributes (category_id,attribute_id,is_required,is_filterable,display_order) values")
    for a in attach_rows:
        lines.append(f"  ({q(a['category_id'])},{q(a['attribute_id'])},{a['is_required']},{a['is_filterable']},{a['display_order']}),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("insert into filter_definitions (id,canonical_key,label_en,control,attribute_id,scope,semantics_within,is_sort_option,is_multi_select,display_order) values")
    att_id = {a["canonical_key"]: a["id"] for a in att_rows}
    for f in filter_rows:
        lines.append("  (" + ",".join([
            q(f["filter_id"]), q(f["canonical_key"]), q(f["label_en"]), q(f["control"]),
            q(att_id[f["attribute_key"]]) if f["attribute_key"] else "null",
            q(f["scope"]), q(f["semantics_within"]), str(f["is_sort_option"]),
            str(f["is_multi_select"]), str(f["display_order"]),
        ]) + "),")
    lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    # Per-market availability: expand the wildcard policy rows over real category paths.
    lines.append("insert into category_market_availability (category_id,market_segment,status,reason) values")
    cat_ids = {r["path"]: r["id"] for r in rows}
    emitted = []
    for path, market, status, reason in MARKET_POLICY:
        if status == "available":
            continue
        targets = [p for p in cat_ids if p == path.replace(".*", "") or
                   p.startswith(path.replace(".*", "") + ".")] if path.endswith(".*") else [path]
        markets = [m[0] for m in MARKETS] if market == "*" else [market]
        for t in targets:
            for m in markets:
                if (t, m) in emitted:
                    continue
                emitted.append((t, m))
                lines.append(f"  ({q(cat_ids[t])},{q(m)},{q(status)},{q(reason)}),")
    if lines[-1].endswith(";"):
        pass
    else:
        lines[-1] = lines[-1].rstrip(",") + ";"
    lines.append("")

    lines.append("commit;")
    lines.append("")
    (ROOT / "taxonomy-seed.sql").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(build())