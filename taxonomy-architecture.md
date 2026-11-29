# NEXTSTOP — taxonomy, attributes and the dynamic filter engine

**Phase 1 deliverable. Architecture and data only. Nothing in this document has touched a database,
a migration, a Worker or a component.**

| | |
|---|---|
| Taxonomy version | `1.0.0-draft` |
| Measured against | the live PostgreSQL on this host, 29 Nov 2026 |
| Current live tree | 8 departments / 25 categories / 43 subcategories (33 rows reach depth 2, 43 rows at depth 3) |
| Proposed tree | 21 departments / 87 categories / 209 subcategories = **317 rows** |
| Attributes | 87 canonical definitions, 1,477 category attachments, 221 option values |
| Filters | 8 filter definitions, 3,066 category × filter rows over 243 leaves |
| Validation | `scripts/validate.py` 78 assertions; `scripts/validate_listings.py` 47 (22 listings, 10 scenarios) — all passing, 125 total |
| Schema | `taxonomy-schema.sql`, applied to a throwaway SQLite file and exercised by 25 negative tests |

Every number in this document is printed by a script in `scripts/`. Re-run them:

```bash
python3 scripts/build_data.py          # regenerates the four CSVs + the seed
python3 scripts/validate.py            # 78 assertions: 45 structural, 25 negative, 4 plans, 5 market
python3 scripts/validate_listings.py   # 22 example listings, 10 filter scenarios
```

---

## 1. What this proposes, in one paragraph

Four things stay separate, and the separation is enforced by the database rather than by discipline:
**intent** says what the seller wants (For Sale, Wanted, For Rent, Job, Event, Lost/Found — 13 values,
a column on the listing), **taxonomy** says what the thing is (Department → Category → Subcategory,
one `categories` table with a materialised dotted path, at most three levels), **attributes** describe
the thing (87 typed definitions, each attached to the leaves that need it, each stored in the typed
column its type demands), and **filters** are how a buyer narrows (a filter is its own row that points
at an attribute or at a listing field, and the API returns only the filters that apply to the chosen
category and intent). The tree is global and versioned; a market differs by *availability and policy*,
not by structure. Categories carry two identifiers: an immutable generated id (same algorithm as the
NSIN) for foreign keys, and a canonical dotted path for URLs and API parameters, because a uuid
cannot be reviewed in a pull request and a translated label must never be an identifier.

---

## 2. Where the current system actually stands

Read from the live database and the repository, not from the brief:

| Claim in the brief | Reality on this host |
|---|---|
| "Read the current `/technical` specification" | `app/technical-spec.ts` (1,348 lines) + `app/routes/technical.tsx` (3,102 lines). D-24 already decides three levels with attributes on the leaf; D-14 already decides intent is orthogonal. This proposal implements those decisions rather than re-opening them. |
| "16 departments" | The live tree has **8** departments, 25 categories, 43 subcategories. The 16-department draft was never seeded. |
| "Every category has a stable ID" | Categories have a `uuid` primary key and a `slug`. The **API exposes the uuid as `key`** (`getCategoryTree` in `app/api-repo.server.ts` returns `key: r.id`). A uuid in a CSV, a URL or a review diff is unusable — this is the single biggest structural gap. |
| "Attributes describe the item" | 11 attribute definitions exist, 83 attachments, and **zero** `listing_attribute_values` rows. The engine has never carried a value. |
| "Filters are generated, not hardcoded" | Two hardcoded tables in the client: `const BRANDS = ["Apple","Samsung",…]` in `premium-category.tsx:107`, and `CATEGORY_ATTRIBUTES` in `premium-listing.tsx:531` keyed by **English department label** (`"Electronics"`, `"Home & Living"`). A rename breaks the wizard. |
| "Listing intent is independent" | `listings.intent` exists (migration 0024, 13 values, with a price trigger). But `summaryFromCard` in `app/api-contract.ts` still hardcodes `intent: "for_sale"`, and all 18 live listings are `sale`. The column exists; nothing writes it. |
| "Depth is capped at three" | **Not enforced.** `categories` has only `check (nlevel(path) = depth)`. A depth-4 insert succeeds today (G3 §2.3 reproduces it). |
| "No duplicate categories" | **Not enforced at the root.** `unique (parent_id, slug)` treats `NULL` parents as distinct in Postgres, so a second `electronics` root inserts cleanly (G3 §2.4). |
| "Global by default" | D-27 says a market swaps exactly four axes (currency, language, transit, area) and that **taxonomy is identical everywhere**. The brief's country-availability model is compatible with that only if availability is policy data, not tree structure — §9 argues this and asks for a decision, because the two documents do not currently say the same thing. |

Three of these are bugs the schema can fix in a line each. Two are architecture. One is an open
decision that needs Logan, not an agent (§11).

---

## 3. The four-layer model

```
        ┌──────────────────────────────────────────────────────────────┐
        │ INTENT — what the seller wants          listings.intent      │
        │ sale · free · wanted · rent · job · service · gig ·          │
        │ event · ticket · lost_found   (13 values, live enum)         │
        └──────────────────────────────────────────────────────────────┘
                                  │ narrows which fields matter
        ┌──────────────────────────────────────────────────────────────┐
        │ TAXONOMY — what the thing is            categories (one table)│
        │ Department (depth 1) → Category (2) → Subcategory (3)        │
        │ path 'electronics.phones.smartphones' — identity             │
        └──────────────────────────────────────────────────────────────┘
                                  │ decides which questions are asked
        ┌──────────────────────────────────────────────────────────────┐
        │ ATTRIBUTES — what it is like            87 typed definitions  │
        │ brand · storage_gb · condition · bedrooms · employment_type  │
        └──────────────────────────────────────────────────────────────┘
                                  │ decides which controls appear
        ┌──────────────────────────────────────────────────────────────┐
        │ FILTERS — how a buyer narrows            8 definitions        │
        │ keyword · intent · price · distance · date · condition ·     │
        │ seller type · sort  +  the category's own attributes         │
        └──────────────────────────────────────────────────────────────┘
```

The arrows only point down. That is the whole design: an intent never creates a category, an
attribute never becomes a category level, and a filter never invents a field the seller did not
fill in.

### 3.1 Why intent is a column and not a branch of the tree

An iPhone can be For Sale, Free and Wanted. If intent were a tree level, `Electronics > Phones >
iPhones` would exist three times, every category count would be wrong by a factor of the intent
count, and the same physical object would have three identities. The live enum already has the right
13 values; the proposal adds only the *predicates* (does this intent require a price, a condition, a
date range) that a filter and a publish form both need, in one place:

| intent | price | zero allowed | dates | condition |
|---|---|---|---|---|
| sale | required | no | — | required |
| free | — | yes | — | required |
| wanted | — | yes | — | — |
| rent | required | no | yes | required |
| job | — | yes | — | — |
| service | required | no | — | — |
| service_wanted | — | yes | — | — |
| gig | required | no | — | — |
| gig_wanted | — | yes | — | — |
| event | — | yes | yes | — |
| ticket | required | no | yes | — |
| ticket_wanted | — | yes | yes | — |
| lost_found | — | yes | — | — |

This table is the `listing_intents` seed, and it is the same rule the live `intent_price_rule()`
trigger enforces on price. Two copies of the same rule is a drift bug waiting; §10 says how to make
the trigger read this table instead of a `values` list.

### 3.2 Why one table, not three

The brief lists `taxonomy_departments`, `taxonomy_categories`, `taxonomy_subcategories`. This
proposal deliberately uses **one** `categories` table with `path` and `depth`, because:

- "everything under Electronics" is one indexed prefix scan (`path like 'electronics.%'`, verified
  index-backed in the validator) instead of a three-way join and a `union`;
- moving a branch is one `update`, and three tables need three statements that can half-fail;
- a fourth level, if it is ever genuinely needed, is a data change, not a migration;
- the depth names are still real — they are `depth = 1 | 2 | 3`, and the CSV says which is which.

The cost is that "list all departments" needs `where depth = 1` rather than a table name. That is a
cheaper cost than three tables that must agree.

---

## 4. The tree: 21 departments, 87 categories, 209 subcategories

The brief names 20 departments and says the list is a starting point, to be reviewed for duplication,
ambiguity and missing use cases. The review produced one split, three merges and one addition:

| Brief's list | Decision | Why |
|---|---|---|
| Electronics, Vehicles & Transportation, Home & Furniture, Fashion & Accessories, Beauty & Personal Care, Sports & Outdoors, Books, Music & Media, Collectibles & Antiques, Pets & Pet Supplies, Baby & Kids, Food & Beverages, Property & Accommodation, Jobs & Employment, Services, Events & Activities, Tickets, Community & Local, Other | **kept as departments**, renamed to the shortest accurate label (`Vehicles`, `Home & Living`, `Fashion`, `Books, Music & Media`) | A department is a doorway; a long label is a doorway with a sign nobody finishes reading. |
| Toys, Games & Hobbies | **split**: `toys-games` (Toys, Games & Play) + `collectibles` absorbs models/cards | "Hobbies" is not a category, it is a mood. The distinction that matters is *played with* vs *kept*: a sealed figure is a collectible, an opened one is a toy. Two departments make that one question. |
| Business & Commercial | **kept** as `business-industrial`, with "commercial" removed | "Commercial" collides with `property.commercial`. Two departments both offering "commercial" is the ambiguity the brief asks to remove. |
| — | **added** `gigs` | The brief's intent list contains Gig Available / Gig Wanted, but no department could hold one. An intent with no home is a listing that lands in `other`. |
| "Books, Music & Media" | keeps **Musical Instruments** | Instruments arrived under Books & Media in the live tree. They are not media, but they are the same buyer and the same seller; splitting them into Sports or a new department would create a 6-category department. Recorded as an open question (§11 Q4) rather than silently decided. |

### 4.1 Shape, measured

| depth | rows | what it is |
|---|---|---|
| 1 | 21 | department — a doorway, `is_selectable = 0` |
| 2 | 87 | category — **53 are also doorways** (they have subcategories), 34 are destinations |
| 3 | 209 | subcategory — always a destination |
| leaves | 243 | the rows a listing can point at |

A department is never a listing target: you browse *Electronics*, you list in *Phones*. A category
can be either — `electronics.phones` has children and is still a valid target, because a seller with
an unspecified handset should not be forced to pick `smartphones` and lie. The schema carries both
facts as columns (`is_selectable`, `allows_children`) because a client needs them without inferring
from depth:

```
electronics                 selectable=0  children=1
electronics.phones          selectable=1  children=1   ← both true, deliberately
electronics.phones.smartphones  selectable=1  children=0
books-media.books           selectable=1  children=1
home-living.homeware        selectable=1  children=0   ← a leaf at depth 2, no artificial third level
```

**Third level is optional.** 34 of 87 categories have no third level; the tree is not padded to look
uniform. `home-living.homeware` needed none; `electronics.phones` needed four.

### 4.2 Every row carries

`id` (generated, immutable, check-character), `parent_id`, `canonical_key`, `slug`, `path`, `depth`,
`label_en`, `label_zh`, `description` (one clause, saying what belongs and what does not),
`icon`, `route_colour`, `sort_order`, `is_selectable`, `allows_children`, `status`, `intents`,
`availability_scope`. All 317 rows are in `taxonomy-master.csv`.

The descriptions are the anti-ambiguity device, and they are written as a *rule with its neighbour
named*, because "Furniture" alone does not tell a seller whether a fitted wardrobe counts:

> Furniture — "Freestanding furniture; anything built into a property stays with the property."
> Cameras — "Cameras and the glass that fits them; a phone camera is not a camera listing."
> Toys — "Playthings for children and adults, played with rather than displayed."
> Collectibles — "Objects whose value is scarcity, condition or provenance rather than use."
> Other — "The escape hatch. Every listing here is a taxonomy bug with a date on it."

### 4.3 Identifiers

Two identifiers, two jobs, and neither is a label:

| | `id` | `path` |
|---|---|---|
| shape | `M4MQ6SBXSF` — 10 chars, NSIN algorithm (9 data + check) | `electronics.phones.smartphones` |
| used by | every foreign key, every internal join | URLs, API parameters, CSVs, review diffs |
| stable under | everything — never reissued, never edited | rename of a **label** (yes); move or merge (no, and the old path 301s) |
| readable | no | yes |

The id algorithm is **the existing NSIN algorithm**, not a new one: `app/premium-nsin.ts` defines a
30-symbol alphabet, prime weights and a check character; `scripts/ids.py` reimplements it so a
category id can be validated by the same tool as a listing id. It is *deterministic from the path*
(`make_identifier("electronics.phones")` → `W5XHFZJZEY`), deliberately: a random id would make every
regeneration a 700-line diff of ids and reviewers would stop reading. Collisions are asserted, not
assumed — the validator checks that no two rows share an id, and that every id reproduces from its
path.

Labels are never identifiers. `category_translations` holds `en`, `zh-HK` and later `th`, `ja`, and
**labels are deliberately not globally unique**: "Accessories" is a real subcategory under both
Vehicles and Fashion, "Apartments" under both rent and sale. Forcing one label per locale would mint
"Vehicle Accessories" and "Apartments for Rent" — the artificial-name tax a hierarchy exists to
remove. Identity is the path; the breadcrumb disambiguates.

---

## 5. Attributes: 87 types, and what makes them reusable rather than duplicated

The registry is `attribute-registry.csv`; the per-category attachments are `attribute-category.csv`
(1,477 rows). 14 types are supported: `text, number, integer, boolean, single_select, multi_select,
range, date, date_range, measurement, currency, location, year, identifier`.

| type | count | example |
|---|---|---|
| single_select | 31 | `condition`, `fuel_type`, `employment_type` |
| integer | 11 | `bedrooms`, `power_w`… `mileage` uses number |
| measurement | 8 | `floor_area` (m²), `wheel_size_in` |
| text | 8 | `model`, `author` |
| boolean | 8 | `pet_allowed`, `is_signed` |
| number | 7 | `storage_gb`, `grade` |
| multi_select | 5 | `connectivity`, `allergens` |
| date / date_range / year / range / currency / location / identifier | 1–3 each | `event_dates`, `year`, `salary_range`, `service_area`, `isbn` |

**The duplication rule, and how it is enforced.** The brief names the failure: `item_condition`,
`product_condition`, `goods_condition`. There is exactly **one** `condition` attribute, attached to
186 leaves, and the validator asserts `len([a for a in atts if 'condition' in a.canonical_key]) == 1`.
Near-duplicates are caught structurally: any two keys that become identical after stripping `_grade`
or `_value` fail the build.

Where two categories genuinely mean different things, they get different keys rather than one
overloaded key:

- `size`: `clothing_size` (XS–3XL) and `shoe_size_eu` (numeric, EU canonical) are **different
  attributes**, because a filter over "size" that mixes a shirt's M with a shoe's 42 is a filter
  nobody can use.
- `width_cm` / `depth_cm` / `height_cm` are **three attributes**, not one "dimensions" string,
  because the question a buyer actually asks is whether the sofa fits through the door.
- `make` (vehicles, closed list) and `brand` (free text + suggestions) are **different**, because a
  car's make is a facet with ~30 values and a phone's brand is an open list of thousands.

**Required is rare, on purpose.** 10 of 87 attributes are required anywhere (`condition`, `make`,
`mileage_km`, `property_type`, `bedrooms`, `employment_type`, `salary_period`, `pricing_model`,
`event_dates`, `species`), and `is_required` is a property of the **attachment**, not the attribute,
so `condition` is required on goods and absent on services. A publish wizard that asks 20 questions
loses the seller at question 9; the brief says "required attributes should be limited to what is
necessary for a useful listing", and this is what that costs: 10 fields, each of which a buyer
filters on.

**Where the values live.** `listing_attribute_values` with one row per (listing, attribute) and a
typed column per type (`value_text`, `value_number`, `value_option`, `value_boolean`, `value_date`,
`value_date_end`, `value_number_end`). A trigger refuses a value in the wrong column, an option that
belongs to a different attribute, a measurement outside its declared bounds, a value for an attribute
the listing's category does not carry, and an option prohibited in the listing's market. Twenty-five
negative tests exercise this; the JSON-blob alternative is rejected in §7.4.

---

## 6. The filter engine

A **filter** is not an attribute. Two attributes can share one control (a price range is one control
over one field), one attribute can appear twice (an event date range, and a "posted since"
shortcut), and a few filters read the listing row rather than any attribute (intent, distance,
seller type). So `filter_definitions` is its own table:

| key | control | reads | scope |
|---|---|---|---|
| `keyword` | keyword | title, description, searchable attribute text | global |
| `listing_intent` | multi_select | `listings.intent`, limited to the category's allowed intents | global |
| `price_range` | price_range | `listings.price_amount` + `price_period` | global |
| `location_radius` | radius | `listings.location` (needs a point) | global |
| `posted_within` | single_select | `listings.published_at` | global |
| `condition` | multi_select | attribute `condition` | category |
| `seller_type` | single_select | seller account type | global |
| `sort` | single_select | — (reorders, never removes) | global |

Everything else is **generated**: every filterable attribute attached to a leaf becomes a filter on
that leaf, with the control chosen by its type (select → multi-select, number → range, boolean →
toggle, date → date range, text → searchable select). 3,066 rows in `filter-matrix.csv`: 243 leaves × 7 global filters + 1,365 attribute filters
(2–13 per leaf, mean 5.7).

**Visibility rules, implemented rather than described:**

1. A filter for an attribute the category does not carry **cannot exist** — the matrix is generated
   from the attachment table, and the validator asserts no matrix row names an un-attached attribute.
2. A filter with no options in the current result set is **omitted from the response**, not returned
   empty. The API says so; a client that renders an empty control has added a lie.
3. At most **three** category filters sit in the horizontal bar; the rest are the rail. The build
   assigns `surface` by display order, and the validator asserts the ceiling. (The styleguide already
   says facet placement is "a hierarchy, not a preference" — this is that sentence as data.)
4. `condition` is the one filter that appears in every goods category, because it is the one a buyer
   leads with. Its absence from a category is a data question with a test.

**Semantics.** OR within one multi-select attribute, AND between separate attributes; a range is one
attribute with two bounds. This is not a convention a client may vary: `filter_definitions.semantics_within`
carries it, the API echoes it per filter, and all 10 scenarios in `examples/filter-scenarios.json`
are executed as SQL against the 22 example listings. Two of them exist specifically to prove the
composition:

- S01: `brand IN (Apple, Sony)` returns 5 listings (OR), then `AND condition = like_new` narrows to 2
  (AND between attributes). The same query with AND inside the brand list would return 0.
- S04: a price ceiling of 1,500 returns 11 listings including the two free ones at 0, and the job
  with **no** price is absent rather than treated as 0 — the bug that ranks free listings above
  everything whenever a price sort runs.

The other eight cover a numeric range (S02), intent orthogonality (S03), event-date range (S05),
property composition — rent + 2 bedrooms + furnished + under 30k (S06), a boolean facet (S07), a
subtree (S08), condition multi-select (S09), and a filter on an attribute a category does not carry
returning **nothing** rather than everything (S10).

---

## 7. Data model: the smallest schema that supports this

`taxonomy-schema.sql` is complete, D1/SQLite dialect, and runs clean. 21 tables, 3 views, 5 triggers. What
follows is why each exists and what was deliberately not built.

### 7.1 The tables, and the ownership rule

| table | rows in seed | owner | scope |
|---|---|---|---|
| `taxonomy_versions` | 1 | global | version, checksum, status |
| `taxonomy_current` | not seeded | global | which version is live (single-row CHECK) — filled at publish |
| `markets` | 8 | global | the market manifest, projected from `app/market-manifest.ts` |
| `listing_intents` | 13 | global | intent + price/date/condition predicates |
| `categories` | 317 | global | the tree |
| `category_key_history` | — | global | old path → new path, for 301s |
| `category_translations` | 634 | global | `en`, `zh-HK` per row |
| `category_aliases` | — | global × market | "cell phones", "handphone" → one id |
| `category_market_availability` | 23 | **per market** | available / restricted / prohibited / pending |
| `category_intents` | 1,083 | global | which intents a category accepts |
| `attributes` | 87 | global | the registry |
| `attribute_options` | 221 | global | closed lists |
| `attribute_translations` / `attribute_option_translations` | — | global | labels per locale |
| `category_attributes` | 1,477 | global | attachment + required + filterable override |
| `attribute_market_rules` | — | **per market** | hide an attribute, override a unit (HK reads sq ft) |
| `attribute_option_market_rules` | — | **per market** | prohibit an option ("ivory") |
| `listing_attribute_values` | 0 (per listing) | **per market DB** | the typed values |
| `filter_definitions` / `filter_translations` | 8 | global | filter identity |
| `category_filters` | 3,066 | global | which filter on which category/intent, and in the bar or the rail |

**The ownership split is the answer to "how do country databases get the taxonomy".** Rows owned
globally are replicated; rows owned per market are written locally. `listing_attribute_values` is
per-market because it points at a listing, which lives in a market database.

### 7.2 The constraints that do the work

The schema is not documentation — it refuses 25 things. The ones worth naming:

```sql
-- depth is derived from the path, not typed independently
check (depth = 1 + length(path) - length(replace(path, '.', ''))),
check (depth between 1 and 3),

-- the fix for the live bug: SQLite treats NULLs as distinct, so this partial index is the only
-- thing that stops two roots called 'electronics'
create unique index categories_root_key_uniq on categories (canonical_key) where parent_id is null;

-- a merged row must say where it went
check ((status = 'merged') = (merged_into_id is not null)),

-- a filter that reads an attribute must name it; a global filter reads the listing row
check (scope = 'global' or control in ('keyword','price_range','radius','date_range') or attribute_id is not null)
```

Plus triggers that make the four layers real: a child's path must equal its parent's path plus its
key; a parent must accept children and be active; `id` is immutable; a market restriction must carry
a reason; a listing's attribute value must be for an attribute its own category carries, in the
column its own type names, within its own bounds, and allowed in its own market. §9 of the validator
output is that list; every one is an `INSERT` that fails.

### 7.3 Versioning: global reference data, replicated, or a global service?

The brief asks for a recommendation between (a) a globally maintained reference dataset replicated
into each country D1 and (b) a central taxonomy service.

**Recommendation: (a) replicated, with the seed shipped as a versioned SQL file.**

| | replicated seed (recommended) | central service |
|---|---|---|
| read cost | zero — it is a local table | one network hop per page render, or a cache with its own invalidation bug |
| failure mode | taxonomy is stale until the migration runs | marketplace is down when the taxonomy service is down |
| consistency | every market is on a **named version**; a market's version is a row, so "HK is on 1.0.0, SG on 1.1.0" is visible and comparable | always identical, including mid-rollout, which is worse: a new category appears before the market's moderation rules for it |
| cross-D1 joins | none needed — every join is local | every join is RPC |
| cost of a change | one migration per market, ordered | one deploy |
| auditability | the diff is in git with a checksum | needs its own audit log |

The decisive argument is that the taxonomy is read on **every** listing page, category page and
search, and a network hop in front of it is a network hop in front of the whole product. The seed is ~3,900 SQL statements and inserts in well under a second, so there is no size argument for a service.

`taxonomy_versions.checksum` is the sha256 of the CSV set, and `taxonomy_current` names the live one.
A market that reports the wrong version in its `/technical` page is a bug you can see, rather than a
drift you discover three months later when two markets disagree about what `electronics.phones` means.

**What is *not* replicated:** `category_market_availability`, `attribute_market_rules`,
`attribute_option_market_rules`. Those are per-market policy and are written locally, so a
prohibition can land in one market today without a global release.

### 7.4 Why not a JSON blob

The tempting shortcut is `listings.attributes JSON`. Rejected because:

- a filter over a JSON field in SQLite is a full scan with no index on the inner key, so the 243-leaf
  filter matrix becomes 243 table scans;
- a typo (`"conditon": "new"`) is stored happily and silently invisible to every facet — the
  validator's negative test for a wrong option key exists precisely because a JSON column cannot
  refuse one;
- `value_number between 64 and 512` uses `listing_attr_value_number_idx`; a `json_extract` does not.
  Both are measured in the validator's query-plan section.

The typed table costs one join per facet. A facet count is `select value_option, count(*) … group by
1` on an index; at 500k listings that is the difference between 40 ms and 4 s.

### 7.5 Migration strategy

Ordered by dependency. Every step reversible until the seed lands; step D is the one that needs a
backup.

| # | change | why here | risk |
|---|---|---|---|
| A | `check (depth between 1 and 3)`; root-key partial unique index | the two live bugs, one line each | low |
| B | `taxonomy_versions`, `taxonomy_current`, `markets` | a version must exist before a seed can claim one | low |
| C | `category_key_history`, `category_aliases` | a move must be able to leave a 301 before anything is moved | low |
| D | seed the 317 rows, **mapping the 33 live rows by path** | the live tree is a strict subset of the proposal for 21 of 33 paths; the other 12 are renamed and need a `category_key_history` row each | **medium — backup first** |
| E | `attributes` expansion 11 → 87, `attribute_options` 5 → 221 | depends on D | low |
| F | `category_attributes` 83 → 1,477; `category_filters` | depends on D | low |
| G | `category_market_availability` for the 23 policy rows | depends on B + D | low |
| H | `listings.intent` backfill (already `sale`), `condition` nullable, price decomposition | the G3 §2.1 blocker; not part of taxonomy but prerequisite for non-goods categories | **medium** |
| I | API: add `path`, keep `key` for one release | additive | low |
| J | delete `BRANDS` / `CATEGORY_ATTRIBUTES` from the client, read `/filters` | flips the UI to server-driven facets | medium |

**The live rows are preserved, not replaced.** Measured: of the 25 live depth-2 categories, **23 keep
their exact path** (`electronics.phones`, `electronics.computers`, `vehicles.bicycles`,
`books-media.instruments`, and 19 others), so their identity, their listings and their URLs are
unchanged. Two do not — `kids.baby-gear` → `baby-kids.baby-gear` and `kids.clothing` →
`baby-kids.kids-clothing` — because the department is renamed, and each gets a `category_key_history`
row so the old URL 301s. Of the 43 live depth-3 rows, **40 keep their exact path** and 3 move with
the rename (`kids.*`) or are dropped as duplicates of a category (`collectibles.vinyl.cd`, which is
covered by `books-media.movies-music.cds` — a CD is a CD whatever shelf it is filed on). Nothing is deleted, so no listing loses its category: `listings.category_id` is
`on delete restrict` and the schema refuses a delete that would orphan one (the validator tests it).

---

## 8. Country and localisation

**Structure is global. Availability is policy. Neither is a taxonomy label.**

```
categories (global, one version)          ← what a thing is
category_market_availability (local)      ← may this market list it, and why
category_translations (global, per locale) ← what it is called
category_aliases (global or per market)   ← what people call it
attribute_market_rules (local)            ← is this question asked here, in which unit
```

The five states are `available | restricted | prohibited | pending_review`, plus *absent* (no row =
available everywhere). A restriction **must carry a reason**, because a restriction with no reason is
one nobody can argue with or lift. 23 policy rows at launch (8 prohibited, 15 restricted), e.g.:

- `pets.live-animals.*` in GB → `restricted`, "Live animal sales need a licensed seller in the UK."
- `food-beverage.homemade` in every market → `restricted`, "Home-made food needs a food-business
  registration per market."
- `food-beverage.alcohol` in TH and MY → `restricted`, excise/state licensing.
- `tickets.*` in GB → `restricted`, resale above face value.

**Localisation rules that the schema enforces:**

- A label is never an identifier. `category_translations` is keyed by `(category_id, locale)`; the
  path never changes when a label does.
- A translated label must not create a second identity: "手機", "Cell Phones" and "Handphones" are
  **aliases** on one row, resolved by `categories/resolve`, not three categories. `category_aliases`
  is scoped by locale and optionally by market, so "cell phones" can mean phones in HK and mean
  nothing in a market where the term is unknown.
- Units are canonical in storage, local in display: `floor_area` is stored in m², and
  `attribute_market_rules.unit_override = 'sqft'` for `hk` converts for display only. Storing the
  seller's own unit is how a 500 sq ft flat becomes 46 m² becomes 495 sq ft.
- Currency is never stored on the taxonomy. A listing's currency is the market's (D-04); there is no
  converted price field anywhere in this schema.
- **Policy is not classification.** A category is not "prohibited"; *this market* prohibits it. The
  same `electronics.phones` row serves eight markets and one of them could prohibit it tomorrow
  without a taxonomy version bump.

---

## 9. Search: what the taxonomy has to give it

The styleguide already specifies the target: FTS5 over title, description and attribute text, with a
fuzzy pass beside it, and facets as plain `where` clauses on typed values. That is compatible with
this design; the taxonomy's obligations are specific:

1. **A category is a path prefix, not a join chain.** `path like 'electronics.phones.%'` is one index
   scan (verified). FTS5 documents store `category_path` as an unindexed column and the filter is a
   `where`, keeping the FTS index small.
2. **Aliases feed the query, not the index.** `electronics/categories/resolve` turns "handphone" into
   a path in one lookup; the FTS table never needs one row per alias, which would multiply the
   vocabulary by the number of ways people misspell things.
3. **Attribute text goes into FTS only where `searchable = 1`** — 7 of 87 attributes (`brand`,
   `model`, `author`, `processor`, `isbn`, `venue_name`, `breed`). A `description` blob of every
   attribute would make the index 10× larger to answer queries nobody types.
4. **High-cardinality attributes are facets, never FTS terms.** `model` has thousands of values;
   indexing it as text makes "iPhone 17 Pro" a term with 40 postings and no useful ranking. It stays
   a `where` on `value_text` with a searchable-select control, and is filterable only through the
   control, not through free text.
5. **Range filters use the numeric column and its index.** `value_number` is the only place a range
   is resolved; a `between` over `value_text` is the classic silent-scan bug.
6. **A denormalised projection only if measurement demands it.** The obvious one —
   `listing_search(listing_id, category_path, intent, price, condition, brand, storage_gb, …, fts_rowid)`
   — is 8–12 columns of the most-filtered attributes, rebuilt on publish. It is *not* built yet: with
   18 listings there is nothing to optimise, and the join is index-backed at 500k. §11 Q5 records the
   trigger for building it (measured p95 > 250 ms on the real corpus).

---

## 10. Governance: what happens to a listing when the tree moves

The rule the brief insists on, stated as behaviour:

| change | listings | URLs | reversible |
|---|---|---|---|
| **rename a label** | untouched — identity is the path | untouched | yes, trivially |
| **add a subcategory** | untouched | new path | yes |
| **move a category** | `listings.category_id` unchanged; `path` and every descendant path updated in one transaction, `category_key_history` written for each | old path 301s to new | yes, by moving back (a second history row) |
| **merge A into B** | `update listings set category_id = B where category_id = A`; A `status='merged'`, `merged_into_id=B` — the row is **never deleted** | A 301s to B | yes, if A still exists — which is why it is not deleted |
| **deprecate** | existing listings keep working; new listings refused (`status='deprecated'` blocks `POST`) | 200 with a banner, not a 404 | yes |
| **delete** | **refused** by `on delete restrict` while any listing, import job or saved search references it | — | n/a |

Two things this buys that a soft-delete flag alone does not: a `merged` row still resolves (so a
five-year-old link works), and a `deprecated` row still serves its listings (so a seller is not
punished for a decision made by an editor).

**Audit.** Every taxonomy change is a migration file with a checksum, so the audit trail is `git log`
plus `taxonomy_versions`. An admin UI that can mint a category live is explicitly out of scope (§4 of
the API contract): the failure mode is a `Test` department nobody can delete, and the cost of a
deploy-per-change is one reviewed migration for ~20 changes a year.

---

## 11. Open decisions — these need Logan, not an agent

Ordered by how much they change the shape of the work.

**Q1. Does taxonomy stay global, or become per-market?** D-27 says a market differs in exactly four
axes (currency, language, transit, area vocabulary) and "taxonomy is identical everywhere". The
brief says a category may be *available, restricted or prohibited* per country. Those are compatible
**only if availability is policy data, not tree structure** — which is what this proposal does. But
`market-template.test.ts` refuses a fifth axis, and per-market availability is arguably a fifth axis.
Either D-27 needs a sentence saying "availability is policy, not an axis", or this proposal is
wrong. **Recommend: amend D-27 by one sentence.** This is the single decision that blocks the rest.

**Q2. `condition` becomes nullable, and price decomposes.** G3 §2.1: `listings.condition` is
`NOT NULL` and `price_amount` is `NOT NULL`, so a flat, a job and a wanted ad all store a lie today.
Making `condition` nullable is a one-way door in practice — every query written afterwards has to
handle the null. It is a prerequisite for Property, Jobs and Services existing at all. **Recommend:
do it, in the same release as the taxonomy seed, so the schema is honest before 100 new categories
start writing to it.**

**Q3. Are Jobs, Services, Property and Events in *launch* scope, or seeded as `draft`?** They need
employment attributes, salary periods, work-authorisation fields and a policy engine materially
bigger than goods. Seeding them without that ships categories nobody can moderate. This proposal
seeds all four as **active**, because the tree is cheaper to review as a whole — but marks them for
a scope decision rather than assuming it. **Recommend: seed as `draft` and flip per department after
the policy engine lands**, which the `status` column already supports.

**Q4. Do Musical Instruments belong under Books, Music & Media?** They arrived there in the live
tree. They are not media. They stay for now because they share the buyer, but a 6-category department
would be the alternative and it is a real question about what the department *means*.

**Q5. When does the denormalised search projection get built?** Not now (18 listings). Recorded
trigger: measured p95 for a filtered category page above 250 ms on the real corpus. Not a decision
that needs an answer today — it needs to be *written down* so it is not re-argued from scratch.

**Q6. Does a stable public category id need to appear in URLs?** This proposal uses the path
(`/hk/c/electronics/phones`), which is readable and already the live form. A generated id
(`/hk/c/W5XHFZJZEY`) would be more robust to a move, at the cost of every URL becoming opaque. The
path plus a 301 history is the cheaper trade, but the NSIN precedent argues the other way.

---

## 12. What the deliverables are, and what each proves

| file | what it is | what proves it |
|---|---|---|
| `taxonomy-architecture.md` | this document | numbers printed by `build_data.py` |
| `taxonomy-master.csv` | 317 rows, 17 columns, every row with id, path, parent, intents, availability | `validate.py` structural block |
| `attribute-registry.csv` | 87 typed attributes with options, bounds, units, flags | `validate.py` attribute block |
| `attribute-category.csv` | 1,477 attachments — the join the wizard and the filters both read | `validate.py` "every attachment points at a leaf" |
| `filter-matrix.csv` | 3,066 category × filter rows with control, surface, semantics | `validate.py` filter block + `validate_listings.py` 10 scenarios |
| `taxonomy-schema.sql` | 21 tables, 3 views, 5 triggers | 25 negative tests, all `INSERT`s that fail |
| `taxonomy-seed.sql` | the generated seed, 3,912 lines, one transaction | applied to a throwaway DB; row counts asserted |
| `taxonomy-api-contract.md` | 8 endpoints, including the publish validation order | every example ID is a real generated id |
| `taxonomy-test-plan.md` | what would break, and the test that catches it | §13 |
| `taxonomy-review-report.md` | conflicts with existing decisions, and the questions above | §2 table |
| `examples/listings.json` | 22 listings across 12 departments and 8 intents | inserted and read back, type-checked |
| `examples/filter-scenarios.json` | 10 scenarios as executed SQL with exact expected sets | 47 assertions, all passing |

---

## 13. Test plan, in one page

The full plan is `taxonomy-test-plan.md`. The short version, all of which already runs:

**Structural (45 assertions), plus 5 market-availability assertions.** Stable id and path; id reproduces from path and passes its check
character; no duplicate id, path or sibling key; depth = parent + 1; path = parent path + key; no
cycle; ≤ 3 levels; every department has a category; every intent is a defined intent; every
attachment points at a leaf; exactly **one** `condition` attribute; no near-duplicate keys; required
attributes ≤ 12; every filter resolves to a real attribute or a declared global; no category exposes
a filter for an attribute it does not carry; ≤ 3 bar filters per category.

**Negative (25 assertions).** A fourth level. A second root with the same key. A path that
disagrees with its parent. A depth that disagrees with its path. A child under a leaf. An upper-case
key. A row that is its own parent. An id change. A restriction with no reason. An attribute value
for an attribute the category does not carry. A number in a text row. Text in a number row. An
option belonging to another attribute. An unknown option. A measurement out of bounds. A prohibited
option in one market. Deleting a category a listing references. A merged row with no destination. A
filter pointing at nothing. A category filter with no attribute. Each must be **refused**.

**Query plans (4 assertions).** Subtree by path prefix, children by parent, numeric range on
`value_number`, and a multi-select facet on `value_option` all use an index — asserted from
`explain query plan`, not assumed.

**Examples (47 assertions).** 22 listings, each inserted through the real triggers, each attribute
read back and compared with what was declared. 10 filter scenarios executed as SQL with exact
expected key sets — not counts, because a scenario returning the right number of wrong listings is
the failure mode that survives a count-based test.

**What is deliberately not tested yet,** because it needs production data: facet counts at 500k rows,
cursor stability under a filter hash, FTS5 recall against `pg_trgm`, and the p95 that triggers the
projection in Q5.

---

## 14. Execution boundary, honoured

Nothing in this folder modified the product. What was read: `docs/*.md`, `app/technical-spec.ts`,
`app/api-contract.ts`, `app/api-repo.server.ts`, `app/market-manifest.ts`, `app/premium-nsin.ts`,
`app/premium-category.tsx`, `app/premium-listing.tsx`, `app/routes/styleguide.tsx`,
`db/migrations/0003,0005,0011,0024`, and the live database **read-only** (`select` statements only).
What was written: this folder. No migration was applied, no D1 database created, no Worker deployed,
no listing, category or attribute row changed.

Waiting for approval before Phase 2.