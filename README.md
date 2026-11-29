# NEXTSTOP — taxonomy design (phase 1)

A proposed category tree, attribute registry and filter engine for NEXTSTOP marketplace, with the
schema, API contract, test plan and a browsable explorer. **Architecture and data only: nothing here
has been applied to the product.** No migration was run, no D1 database created, no Worker deployed,
no client component changed. The live database was read with `select` statements only.

**Explore it visually:** [logansolamanhermes.github.io/nextstoptaxonomy](https://logansolamanhermes.github.io/nextstoptaxonomy/)
— or open [`docs/index.html`](docs/index.html) locally, which is the same self-contained file. Five views: the tree with per-category attributes and filters, the
87-attribute registry, the filter matrix with the buyer's bar/rail preview, 22 example listings, and
the design rationale with the open decisions.

Start with `taxonomy-architecture.md`. If you have five minutes, read §2 (where the current system
actually stands) and §11 (the six decisions that need you).

| file | what it is |
|---|---|
| `taxonomy-architecture.md` | the design, with every number measured by a script in `scripts/` |
| `taxonomy-review-report.md` | conflicts with existing decisions, stale numbers found in the specs, and the open questions |
| `taxonomy-api-contract.md` | 8 endpoints, including the publish validation order |
| `taxonomy-test-plan.md` | what would break, and the test that catches it |
| `taxonomy-master.csv` | 317 rows: 21 departments / 87 categories / 209 subcategories |
| `attribute-registry.csv` | 87 typed attributes |
| `attribute-category.csv` | 1,477 attachments (the join the wizard and the filters both read) |
| `filter-matrix.csv` | 3,066 category × filter rows over 243 leaves |
| `taxonomy-schema.sql` | D1-compatible proposal — 21 tables, 3 views, 5 triggers |
| `taxonomy-seed.sql` | generated seed, one transaction |
| `examples/` | 22 listings across 12 departments, 10 filter scenarios as executable SQL |
| `docs/index.html` | the same data as a browsable explorer (generated; do not hand-edit) |
| `build-report.json` | the counts every document quotes |

## Re-run everything

```bash
python3 scripts/build_data.py          # regenerate the CSVs and the seed
python3 scripts/validate.py            # 78 assertions: structural, cross-file, 25 negative, 4 plans, 5 market
python3 scripts/validate_listings.py   # 47 assertions: 22 listings, 10 filter scenarios
python3 scripts/build_site.py          # regenerate docs/index.html from the CSVs
```

Four scripts exit non-zero on any failure. The 25 negative tests are real `INSERT`s that must be
refused by a real SQLite database built from `taxonomy-schema.sql` — a test that reads the schema
instead would prove nothing.

## What is blocked

Two decisions, both one paragraph for Logan, both in `taxonomy-architecture.md` §11:

- **Q1** — is per-market availability policy data (this proposal) or a fifth market axis (D-27 as
  currently written)? The tree's shape depends on the answer.
- **Q2** — does `condition` become nullable and price decompose into amount + period + type? Without
  it, Property, Jobs, Services, Events and Tickets cannot exist honestly (G3 §2.1).

Phase 2 (migrations, API, UI) starts after those two, not before.
