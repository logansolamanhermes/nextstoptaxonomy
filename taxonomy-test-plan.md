# NEXTSTOP — taxonomy test plan

What would break, and the test that catches it. Every item marked **built** already runs in this
folder; items marked **deferred** need production data or a deployed Worker and say why.

```bash
python3 scripts/build_data.py          # build; fails on any structural error
python3 scripts/validate.py            # 78 assertions — 45 cross-checked structural, 25 negative, 4 query plans, 5 market views
python3 scripts/validate_listings.py   # 47 assertions — 22 listings, 10 scenarios
```

Latest run of both: **125 assertions, 0 failures.**

---

## 1. Structural validation (**built** — `validate.py`)

| # | Assertion | Catches |
|---|---|---|
| 1 | Every row has an id | a hand-edited CSV that lost a column |
| 2 | Every id passes its own check character | a truncated or mistyped id |
| 3 | No two rows share an id | a hash collision, or a duplicated row |
| 4 | No two rows share a path | two categories claiming the same identity |
| 5 | Every id reproduces from its path | a row edited in place rather than regenerated |
| 6 | Every child's parent exists | an orphan from a deleted middle level |
| 7 | depth = parent.depth + 1 | a row that lies about where it sits |
| 8 | path = parent.path + '.' + key | a rename that forgot the descendants |
| 9 | No cycle (parent walk terminates) | `a.b` whose parent is `a.b.c` |
| 10 | No row deeper than 3 | a fourth level creeping in |
| 11 | Roots are depth 1 and path = key | a root with a dotted path |
| 12 | Sibling keys unique | `electronics.phones` twice |
| 13 | Keys are lowercase slugs | `Phones` alongside `phones` |
| 14 | slug = canonical_key | the two drifting |
| 15 | 21 departments, each with ≥1 category | an empty department shipping |
| 16 | Every leaf has an intent list | a category nobody can list in |
| 17 | depth 3 never allows children | a leaf that thinks it is a doorway |
| 18 | Every intent used is defined | a typo'd intent silently unlistable |
| 19 | Attribute keys unique | the `item_condition` bug |
| 20 | Every attribute has a valid type | a type the storage has no column for |
| 21 | Selects have options; non-selects do not | a dropdown with nothing in it |
| 22 | Numeric attributes have bounds | an unbounded `year` accepting 99999 |
| 23 | Every attribute attaches to ≥1 category | dead vocabulary in the registry |
| 24 | Every attachment names a real category and attribute | a broken join after a rename |
| 25 | Attachments point at leaves only | an attribute attached to a doorway nothing lists in |
| 26 | ≤ 12 required attributes | the wizard becoming a form |
| 27 | No near-duplicate keys (`_grade` / `_value` stripped) | two names for one concept |
| 28 | Exactly one `condition` attribute, required and filterable | the specific duplication the brief names |
| 29 | Every matrix filter resolves to an attribute or a declared global field | a filter with no source |
| 30 | Every category filter is attached to that category | a filter from another branch |
| 31 | Every filterable attachment appears as a filter | a field the seller fills that no buyer can filter |
| 32 | Every leaf has exactly 7 global filters | a leaf that lost its price or intent control |
| 33 | No category exposes a filter for an attribute it lacks | a control that matches nothing |
| 34 | ≤ 3 category filters in the bar | the rail collapsing into the bar |

## 2. Negative tests: the database must refuse (**built**)

Each row is an `INSERT` or `UPDATE` that must raise. A test that reads the schema instead of
attempting the write proves nothing.

| # | Attempt | Expected | Why it matters |
|---|---|---|---|
| 1 | insert a depth-4 category | refused | depth cap is a wish today (G3 §2.3) |
| 2 | insert a second root `electronics` | refused | **succeeds in live Postgres today** (G3 §2.4) |
| 3 | insert with a path that disagrees with its parent | refused | a move that half-applied |
| 4 | insert with a depth that disagrees with its path | refused | two sources of truth |
| 5 | insert a child under a non-selectable leaf | refused | the tree growing under a destination |
| 6 | insert an upper-case canonical key | refused | `Phones` and `phones` as two categories |
| 7 | update a row to be its own parent | refused | an unqueryable cycle |
| 8 | update a category's id | refused | every FK silently orphaned |
| 9 | insert a market restriction with no reason | refused | an unarguable restriction |
| 10 | insert a child under a **deprecated** parent | refused | a new branch growing from a retired node |
| 11 | *(control)* insert a restriction **with** a reason | **accepted** | proves 9 fails for the right reason |
| 12 | insert a `storage_gb` value for a car (attribute not attached to that category) | refused | a value no browser can reach |
| 13 | insert a `material` value for a phone (same rule, the other direction) | refused | the rule is not one-sided |
| 14 | insert `value_number` for a text attribute | refused | a number in a text column, invisible to search |
| 15 | insert `value_text` for a number attribute | refused | `"256"` sorting before `64` |
| 16 | insert an option belonging to a different attribute | refused | cross-list contamination |
| 17 | insert an unknown option for the right attribute | refused | a typo stored as a category of one |
| 18 | insert a measurement outside its declared bounds | refused | `storage_gb = 999999` |
| 19 | *(control)* insert `256` GB for a phone | **accepted** | proves 12–18 are not failing on a missing table |
| 20 | *(control)* insert `like_new` condition | **accepted** | same |
| 21 | insert an option prohibited in the listing's market | refused | policy enforced at write, not at render |
| 22 | delete a category a listing references | refused | listings losing their category |
| 23 | mark a category `merged` with no destination | refused | a dead end instead of a redirect |
| 24 | insert a filter pointing at a nonexistent attribute | refused | a control with no data source |
| 25 | insert a category-scoped filter with no attribute | refused | the same, from the other side |

## 3. Query plans (**built**)

Read from `explain query plan`, not assumed:

| query | must use | why |
|---|---|---|
| `path like 'electronics.%'` | `categories_path_uniq` | every subtree browse |
| `where parent_id = ?` | `categories_parent_idx` | every category chooser |
| `value_number between 64 and 512` | `listing_attr_value_number_idx` | every range facet |
| `value_option in (…)` | `listing_attr_value_option_idx` | every option facet |

A `SCAN` on any of these is a performance bug that only appears at scale, which is why it is asserted
at 22 rows where it is still cheap.

## 4. Attribute validation (**built**, via §2)

Beyond the negative tests, the **type round-trip** is asserted for all 22 examples: every attribute
is inserted through the real parser and read back as the declared type — `256` comes back as a
number, `like_new` as an option key (never the label "Like new"), `2026-12-05` as a date, `1` as a
boolean. A storage layer that accepts everything and returns strings is the failure this catches.

The rules that apply at **publish** (§8 of the API contract), each with a case in the plan:

| rule | example that must fail | example that must pass |
|---|---|---|
| attribute not attached to the category | `storage_gb` on a sofa | `storage_gb` on a phone |
| required attribute missing | a `sale` phone with no `condition` | a `service` listing with no `condition` |
| intent not allowed for the category | `rent` on `books-media.books.fiction` | `rent` on `property.residential-rent.apartments` |
| value out of bounds | `bedrooms = 40` | `bedrooms = 2` |
| option not in the declared list | `condition = mint` | `condition = like_new` |
| prohibited in market | `food-beverage.alcohol` in TH | the same category in HK |

## 5. Filter scenarios (**built** — `validate_listings.py`)

Executed as SQL against the 22 example listings; expected sets are key sets, not counts.

| id | scenario | expected | what it proves |
|---|---|---|---|
| S01 | `brand IN (Apple, Sony)` | 5 listings | OR within one attribute |
| S01b | …`AND condition = like_new` | 2 listings | AND between attributes |
| S02 | `storage_gb between 256 and 1024` | 4 listings | numeric range; unset excluded |
| S03 | phones + `intent = sale` | 1 listing, excludes the wanted ad in the same leaf | intent orthogonal to category |
| S04 | price ≤ 1,500 | 11 listings including two at 0 | free listings sort correctly |
| S04b | `price IS NULL` | the job and the lost-property ad | **null price is not zero** |
| S05 | `event_dates` in December | 2 listings | filters the attribute, not `posted_at` |
| S06 | rent + 2 beds + furnished + < 30k | 1 listing | four conditions compose |
| S07 | `pet_allowed = true` | 1 listing | boolean facet; false ≠ unset |
| S08 | subtree `electronics.%` | 5 listings | path prefix |
| S09 | `condition IN (like_new, open_box, good)` | 12 listings | OR of three, silent on listings without the attribute |
| S10 | `storage_gb` on a sofa category | **0 listings** | a filter the category does not carry returns nothing, not everything |

## 6. Country availability (**built for the tree; deferred for the policy engine**)

Built: five assertions against the market view — a market with no prohibitions sees all 317 paths;
a prohibition removes the branch from that market's tree and leaves other markets untouched; a
restriction stays browsable and carries the reason a buyer is shown; every restricted row has one.
Plus the schema's "a restriction must carry a reason" refusal and the trigger that refuses an option
prohibited in the listing's market (tested with `refurbished` in HK). The seed carries 23 policy rows
(8 prohibited, 15 restricted) across 8 markets.

Deferred, and why: a full matrix test — 8 markets × the categories each prohibits — needs the policy
engine that does not exist. The plan for when it does:

| case | expectation |
|---|---|
| category available globally, one market prohibits | appears in 7 trees, absent in the 8th; a 404 in the 8th; no count |
| prohibited category's listing already published | stays readable, flagged, not browsable — a prohibition is not a deletion |
| attribute hidden in one market | absent from that market's filters, present elsewhere |
| option prohibited in one market | refused at publish there, accepted elsewhere |
| unit override (sq ft in HK) | stored in m², displayed in sq ft, filter bounds labelled sq ft |
| market on an older taxonomy version | `taxonomy_current` reports it; the API reports `taxonomy_version` in `meta` |

## 7. Search (**deferred** — needs FTS5 on real data)

| case | expectation |
|---|---|
| "handphone" | resolves to `electronics.phones` via alias, not via FTS |
| "iphone 17" | matches `model` (searchable), ranks strict above fuzzy |
| `brand:sony condition:new` | facet syntax agrees with the filter controls |
| a category with zero results | suggestions are siblings, not the whole tree |
| `storage_gb` free text | **not** an FTS term — it is a facet; a query for "256" should not match a sofa |
| pagination | cursor survives a filter change? No — a changed filter hash is `400 invalid_cursor` |

## 8. Performance (**deferred** — needs 500k rows)

| case | target | measurement plan |
|---|---|---|
| category page, 4 filters, 24 cards | p95 < 250 ms | seed 500k synthetic listings, run the 10 scenarios × 100 |
| facet counts, 8 facets | p95 < 400 ms | if exceeded, cache per (category, intent) for 60 s |
| tree without counts | p95 < 20 ms, cacheable | the response is 317 rows, ~40 KB gzipped |
| subtree with 40k listings | index scan, no temp b-tree | `explain query plan` on the real corpus |
| denormalised projection | build only if the first row fails | the trigger for Q5 in the architecture doc |

## 9. What this plan deliberately does not test

- **UI layout.** The styleguide owns it; the taxonomy's job is to say *what* appears, not where.
- **Translation quality.** The validator asserts that a `zh-HK` label exists for every row and that
  labels are never identifiers; whether 「梳化及椅子」 is the best wording is an editorial review.
- **Admin UI behaviour.** Out of scope by design (§4 of the API contract).
- **Cross-market comparison.** Not a feature.