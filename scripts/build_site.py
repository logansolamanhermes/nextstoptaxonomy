#!/usr/bin/env python3
"""
Build a static, browsable explorer for the taxonomy proposal.

    python3 scripts/build_site.py

Emits `docs/index.html` (self-contained: data inlined, no network, opens from disk) and
`docs/data.json` (the same payload, for anyone who wants to query it).

The payload is **reference-by-key**, not object-per-category. A node carries `a: [[key, required,
order], …]` and `f: [[key, surface, scope, order], …]`; the full attribute and filter records live
once in `attrs` and `filters`. The first version inlined a resolved copy per category and produced a
1.3 MB page for 1,477 attachments — the same object serialised once per category it attaches to.
Resolving in the client costs one pass over 317 nodes and removes most of the download.

Nothing here invents a shape the CSVs do not have: every element comes from taxonomy-master.csv,
attribute-registry.csv, attribute-category.csv or filter-matrix.csv.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"   # GitHub Pages can serve / or /docs, nothing else

INTENT_LABELS = {
    "sale": "For Sale", "free": "Free", "wanted": "Wanted", "rent": "For Rent",
    "job": "Job Opening", "service": "Service Offered", "service_wanted": "Service Wanted",
    "gig": "Gig Available", "gig_wanted": "Gig Wanted", "event": "Event / Activity",
    "ticket": "Ticket Offered", "ticket_wanted": "Ticket Wanted", "lost_found": "Lost / Found",
}

# The seven global controls, in display order. Used to separate "every category gets these" from
# "this category asked for these" — a distinction the UI shows and the matrix encodes.
GLOBAL_KEYS = ["keyword", "listing_intent", "price_range", "location_radius",
               "posted_within", "seller_type", "sort"]


def load():
    for name in ("taxonomy-master.csv", "attribute-registry.csv", "attribute-category.csv",
                 "filter-matrix.csv", "build-report.json"):
        if not (ROOT / name).exists():
            raise SystemExit(f"missing {name} — run scripts/build_data.py first")
    return (
        list(csv.DictReader((ROOT / "taxonomy-master.csv").open(encoding="utf-8"))),
        list(csv.DictReader((ROOT / "attribute-registry.csv").open(encoding="utf-8"))),
        list(csv.DictReader((ROOT / "attribute-category.csv").open(encoding="utf-8"))),
        list(csv.DictReader((ROOT / "filter-matrix.csv").open(encoding="utf-8"))),
        json.loads((ROOT / "build-report.json").read_text()),
        json.loads((ROOT / "examples" / "listings.json").read_text()),
        json.loads((ROOT / "examples" / "filter-scenarios.json").read_text()),
    )


def build():
    rows, atts, joins, matrix, report, examples, scenarios = load()

    # ── the attribute dictionary, once ────────────────────────────────────────────────
    attr_index = {}
    for a in atts:
        attr_index[a["canonical_key"]] = dict(
            key=a["canonical_key"], label=a["label_en"], zh=a["label_zh"], type=a["data_type"],
            unit=a["unit"], required=a["required_default"] == "1",
            filterable=a["filterable"] == "1", sortable=a["sortable"] == "1",
            searchable=a["searchable"] == "1", multi=a["multi"] == "1",
            ncat=int(a["category_count"]), desc=a["description"],
            min=a["min_value"], max=a["max_value"], maxlen=a["max_length"],
            opts=[[k, l] for k, l in zip([x for x in a["options"].split(";") if x],
                                         [x for x in a["option_labels"].split(";") if x])],
        )

    # ── the filter dictionary, once ───────────────────────────────────────────────────
    filter_index = {}
    for m in matrix:
        if m["filter_key"] not in filter_index:
            filter_index[m["filter_key"]] = dict(
                key=m["filter_key"], label=m["label_en"], control=m["control"],
                semantics=m["semantics_within"], scope=m["scope"],
            )

    # ── per-category references ───────────────────────────────────────────────────────
    cat_attrs: dict[str, list] = {}
    for j in joins:
        cat_attrs.setdefault(j["category_path"], []).append(
            [j["attribute_key"], int(j["is_required"] == "1"), int(j["display_order"])])
    for k in cat_attrs:
        cat_attrs[k].sort(key=lambda x: x[2])

    cat_filters: dict[str, list] = {}
    for m in matrix:
        cat_filters.setdefault(m["category_path"], []).append(
            [m["filter_key"], m["surface"], m["scope"], int(m["display_order"])])
    for k in cat_filters:
        cat_filters[k].sort(key=lambda x: (x[3], x[2] != "global"))

    # ── the tree, flat with child references ──────────────────────────────────────────
    nodes = {}
    for r in rows:
        nodes[r["path"]] = dict(
            id=r["id"], p=r["path"], k=r["canonical_key"], l=r["label_en"], z=r["label_zh"],
            d=int(r["depth"]), de=r["description"], i=r["icon"], c=r["route_colour"],
            s=int(r["is_selectable"] == "1"), ch=int(r["allows_children"] == "1"),
            it=[x for x in r["intents"].split(";") if x],
            a=cat_attrs.get(r["path"], []),
            f=cat_filters.get(r["path"], []),
            kk=[],
        )

    roots = []
    for r in rows:
        parent = r["path"].rsplit(".", 1)[0] if "." in r["path"] else None
        if parent and parent in nodes:
            nodes[parent]["kk"].append(r["path"])
        else:
            roots.append(r["path"])

    data = dict(
        v="1.0.0-draft",
        counts=report,
        attrs=attr_index,
        filters=filter_index,
        nodes=nodes,
        roots=roots,
        globalKeys=GLOBAL_KEYS,
        intents=[{"key": k, "label": v} for k, v in INTENT_LABELS.items()],
        examples=examples,
        scenarios=[dict(id=s["id"], claim=s["claim"], expect=s["expect"],
                        proves=s.get("proves", {}).get("claim", ""),
                        proves_expect=s.get("proves", {}).get("expect", [])) for s in scenarios],
    )

    OUT.mkdir(exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (OUT / "data.json").write_text(payload, encoding="utf-8")

    tpl = (Path(__file__).parent / "site_template.html").read_text(encoding="utf-8")
    (OUT / "index.html").write_text(tpl.replace("__DATA__", payload), encoding="utf-8")

    size = (OUT / "index.html").stat().st_size
    print(f"docs/data.json   {len(payload.encode()):,} bytes")
    print(f"docs/index.html  {size:,} bytes")
    print(f"  tree           {report['departments']}/{report['categories']}/{report['subcategories']}"
          f"  ({report['leaves']} leaves)")
    print(f"  attributes     {report['attributes']}  attachments {report['attachments']:,}")
    print(f"  matrix rows    {report['matrix_rows']:,}")
    print(f"  examples       {len(examples)}  scenarios {len(scenarios)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
