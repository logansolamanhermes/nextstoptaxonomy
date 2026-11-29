# NEXTSTOP — taxonomy review report

What conflicts with what is already decided, what is missing, what is ambiguous, what needs a human.
Every claim below is either measured on this host or cites the file and line it comes from.

| | |
|---|---|
| Review date | 29 Nov 2026 |
| Measured against | live PostgreSQL (`categories`, `attributes`, `category_attributes`, `listing_attribute_values`, `listings`), `db/migrations/*`, `d1/schema.sql`, `app/*` |
| Proposal version | `1.0.0-draft` |
| Verdict | **the direction is right and the data is ready; three conflicts and six decisions block implementation** |

---

## 1. Conflicts between the brief and decisions already approved

These are not disagreements with the brief's intent — they are places where implementing it as written
would contradict something the product has already decided and shipped.

### C1 — "Country availability" vs D-27's "taxonomy is identical everywhere" (blocking)

**D-27** (`app/technical-spec.ts:264`): a market differs in exactly four axes — currency, language,
lines and stations, area vocabulary — and "*plan limits, taxonomy, page order, wizard, lifecycle,
moderation, auth and every empty state are identical everywhere and are not per-market data*".
`app/market-template.test.ts` refuses a fifth axis.

**The brief** (§5) asks for country-specific category availability, country-specific attributes,
country-specific allowed values, local terminology and local synonyms.

**Resolution taken:** availability is **policy**, not structure. `category_market_availability`,
`attribute_market_rules` and `attribute_option_market_rules` are per-market tables; the tree, the
attribute registry and the filter matrix stay global and versioned. A prohibition therefore lands in
one market without a taxonomy version bump, and the eight markets browse one tree.

**What still needs Logan:** D-27's sentence is now slightly wrong — a fifth thing *is* per-market
(policy). Either D-27 gains one sentence ("availability and prohibited-value policy are per-market
data; the tree is not"), or this design is rejected. **This is the one conflict that blocks the
rest.** Everything else can proceed either way.

### C2 — The brief's three tables vs the live single-table tree

The brief lists `taxonomy_departments`, `taxonomy_categories`, `taxonomy_subcategories` as three
entities to evaluate. The live database has **one** `categories` table with `ltree path` + `depth`,
and **D-24** already decided "Department → Category → Subcategory … the third level exists only where
the second is too broad to filter on".

Three tables would need three joins for a subtree query, three statements for a move, and a
`union all` for "everything under Electronics". The proposal keeps one table and treats the three
names as **depth values**. `docs/G3_TAXONOMY_V2_IMPACT.md` §5 reached the same conclusion
independently ("I would keep one table and add the depth limit, and say so plainly rather than build
what the document lists"). Not a conflict with the brief's intent — a conflict with its table list,
resolved in favour of the existing decision.

### C3 — The brief's department name "Business & Commercial" collides with `property.commercial`

Two departments both offering "commercial" is exactly the ambiguity the brief asks to remove. Renamed
to `business-industrial` and described as "*bought to run a business rather than to use at home;
office furniture is here, a home desk is not*". The word "commercial" now appears once, in Property.

---

## 2. Bugs in the live schema that this proposal must land before the seed

Each is reproduced, not theorised. All three are one line each and all three get worse the moment
300 categories exist instead of 33.

| # | Bug | Evidence | Fix |
|---|---|---|---|
| B1 | **Depth is uncapped.** `check (nlevel(path) = depth)` enforces consistency, not a limit. A depth-4 insert succeeds; so does depth-5. | `db/migrations/0003_taxonomy.sql` — the comment says "four levels is editorial guidance, not a database constraint". G3 §2.3 probes it. | `check (depth between 1 and 3)` |
| B2 | **Duplicate root keys are allowed.** `unique (parent_id, slug)` treats `NULL` parents as distinct in Postgres, so a second `electronics` root inserts cleanly. | G3 §2.4 probes it. The same bug is *worse* in the D1 copy: `d1/schema.sql:155` has the identical `unique (parent_id, slug)`. | partial unique index `(canonical_key) where parent_id is null` |
| B3 | **A listing can store a value for an attribute its own category does not carry.** Nothing in `listing_attribute_values` references `category_attributes`. | `db/migrations/0005_listings.sql:64` — the comment says "validated against attribute.data_type **in app layer**", and the app layer does not do it (grep: zero writes to that table). | the insert trigger in `taxonomy-schema.sql` §7 |

Plus one that is not a schema bug but a **wizard bug waiting for a rename**:

### B4 — The publish wizard keys its attribute questions on the English department label

`app/premium-listing.tsx:531`:

```ts
const CATEGORY_ATTRIBUTES: Record<string, AttrDef[]> = {
  Electronics: [...],
  "Home & Living": [...],
```

The key is the **label**. Rename "Home & Living" to "Home" (which this proposal does) and the
wizard silently stops asking for material and dimensions — no error, no test failure, just listings
published with fewer fields. `app/premium-category.tsx:107` has the matching `const BRANDS = [...]`,
which is a facet list of nine brands for every category in the marketplace.

Both should be deleted in step J of the migration, not patched. A hardcoded facet list cannot be
made correct by adding entries.

---

## 3. Stale numbers in the existing specs

Found while reading; each is a document disagreeing with its own database. Cheap to fix, and worth
fixing because these numbers are quoted as evidence for decisions.

| Document | Says | Database says |
|---|---|---|
| `app/technical-spec.ts:421` (D-17 evidence) | "11 typed attributes with units, **34 category attachments**" | `select count(*) from category_attributes` → **83** |
| `app/technical-spec.ts:1279` | "exist with 34 category attachments but only 5 options" | 83 attachments, 5 options — the second half is right |
| `docs/G2_DATA_MODEL_APPLIED.md` | "Taxonomy seed (8 top-level, 25 sub, EN + zh-HK)" | 8 / 25 / **43** — the doc predates the third level and never says so |
| `app/api-contract.ts:447` | `intent: "for_sale"` with the comment "default until listings carry an intent column" | the column exists since migration 0024; all 18 rows are `sale` |
| `d1/schema.sql:415` | `intent TEXT check (…)` — **nullable, no default** | Postgres has `not null default 'sale'` | the D1 copy is looser than the source it was converted from |
| `d1/schema.sql:22` | `attributes.data_type TEXT check (data_type in ('text','number','boolean','enum','date'))` | 5 types; this proposal needs 14 |

The `d1/schema.sql` rows matter more than they look: the target engine is D1, and the converted schema
lost `not null` and the default on `intent` while keeping the `check`. A row with a null intent is
legal in the database the product is moving to.

---

## 4. Missing categories — the coverage review

The brief says to review for "duplication, ambiguity and missing major use cases". What the review
found and what was done:

| Gap in the live tree | Consequence today | Added |
|---|---|---|
| No department for jobs, property, services, events, tickets, gigs | six of the thirteen intents have nowhere to live; a flat for rent would be filed under `home-living` | `property` (4 categories, 12 leaves), `jobs` (4/11), `services` (4/16), `gigs` (4/4), `events` (5/5), `tickets` (5/5) |
| No `beauty`, no `food-beverage`, no `toys-games`, no `pets`, no `community`, no `business-industrial` | sellers in those trades file under `other` or the nearest wrong department | 6 departments, 21 categories, 41 leaves |
| `books-media` holds instruments | an instrument under "media" | kept, flagged (Q4) — the alternative is a 6-category department |
| No `lost_found` home | the intent exists, the category does not | `community.lost-found` with `lost` / `found` |
| `electronics` has no TV, no wearables, no smart home | a TV files under `computers` or `audio` | 3 categories, 9 leaves |

Departments the brief lists that were **not** created, deliberately: nothing was dropped — all 20
became 21 by splitting Toys/Hobbies and adding Gigs.

One live department does **not** survive as a department: `kids` becomes `baby-kids`, because the
brief's "Baby & Kids" is what it always meant and "Kids" as a department name collides with
`toys-games` (a toy is for a kid, and filing it under Kids would empty the toy department). The two live
categories under it — `baby-gear`, `clothing` — map to `baby-kids.baby-gear` and
`baby-kids.kids-clothing`, and each gets a `category_key_history` row so the old URL 301s. This is
the only rename that changes a **department** rather than a leaf, which is why it is called out here
rather than buried in the migration table.

---

## 5. Ambiguous classifications — and how each was resolved

An ambiguity resolved by a description is worth more than one resolved by a rename, because the
description is what a seller reads.

| Ambiguity | Resolution |
|---|---|
| A bike helmet: Sports or Vehicles? | **Sports.** Vehicles is for things that carry a person; safety gear is equipment. Stated in `vehicles`' description: "things that carry a person". |
| A gaming PC: Electronics > Computers or Electronics > Gaming? | **Computers.** Gaming is "consoles, the physical games that run on them, and controllers; gaming PCs are under Computers". |
| A graphic novel / manga: Books or Collectibles? | **Books** (`books-media.books.comics`). Collectibles is "value from scarcity or provenance"; a reading copy is not that. |
| A signed first edition: Books or Collectibles? | **Collectibles.** Same object, different intent — the description carries the rule: "the rare, graded or signed copy is a Collectible". |
| A fitted wardrobe: Furniture or Property? | **Property.** "anything built into a property stays with the property." |
| A restaurant's used oven: Home Appliances or Business & Industrial? | **Both exist, deliberately** — `home-living.appliances.kitchen` and `business-industrial.retail-supplies`. The seller's buyer is the discriminator, and the description says so. |
| A room share: Property or Community? | **Property** (`property.residential-rent.rooms`). It has a rent, a lease and a landlord. |
| A meetup group: Events or Community? | **Events** if it has a date and a place; `community` is for things with no object and no venue. |
| A concert ticket: Events or Tickets? | **Tickets.** Events is "something that happens"; Tickets is "admission to something already scheduled". |
| A home-made cake: Food or Services? | **Food** (`food-beverage.homemade`), which is `restricted` in every market because it is a food-safety question before it is a category. |
| A pet: Pets or a "Free" intent? | **Pets**, with `live-animals` carrying the policy rows. Rehoming is `intent=free`, not a category. |

None of these needed a category invented for them. That is the test of whether the tree is the right
shape: eleven hard cases, zero new nodes.

---

## 6. Duplicate attributes — what was consolidated

The brief names the failure mode (`item_condition` / `product_condition` / `goods_condition`). The
review found four real risks and what happened to each:

| Risk | Decision |
|---|---|
| `condition` split by vertical | **one** attribute, 186 leaves, required on every good, and a validator assertion that it stays one. |
| `size` meaning a shirt's M and a shoe's 42 | **two** attributes (`clothing_size`, `shoe_size_eu`), because a facet that mixes them is unusable. This is the case where duplication is *correct*. |
| `dimensions` as one string | **three** (`width_cm`, `depth_cm`, `height_cm`) — the buyer's question is whether it fits through the door. |
| `brand` vs `make` | **two**, deliberately: a car's make is a ~30-value facet; a phone's brand is an open list. Descriptions say which is which. |

The registry has 87 attributes for 243 leaves — 0.36 attributes per leaf, and 10 required anywhere.
That is the number to watch: an attribute registry that grows faster than the tree is a registry
nobody finishes filling in.

---

## 7. The six decisions that need a human

Restated from the architecture doc §11, in the order they block work.

| # | Decision | Recommendation | Blocks |
|---|---|---|---|
| **Q1** | Is per-market availability a fifth axis, or policy outside the axis list? | **amend D-27 by one sentence** — availability is policy data, the tree is global | everything: the seed's shape depends on it |
| **Q2** | `condition` nullable + price decomposed (amount, period, type)? | **yes, same release as the seed** — G3 §2.1 says a one-way door, and it is a door that must be walked through before 100 new categories write to it | Property, Jobs, Services, Events, Tickets — six departments |
| **Q3** | Jobs / Services / Property / Events: launch or `draft`? | **seed as `draft`, flip per department** after the policy engine exists; `status` already supports it | launch scope, moderation load |
| **Q4** | Do Musical Instruments belong under Books, Music & Media? | **stay for now**; it is a question about what the department means, not about the tree | one department's description |
| **Q5** | When is a denormalised search projection built? | **not now**; trigger written down: p95 > 250 ms on the real corpus | nothing today; prevents re-arguing later |
| **Q6** | Does a category need an opaque public id in URLs, or is the path enough? | **path plus a 301 history** (already the live URL form); the NSIN precedent argues the other way | URL stability |

Q1 and Q2 are the two that must be answered before any code. Q3–Q6 can be answered while Phase 2
starts on the parts that do not depend on them.

---

## 8. What is genuinely good in the existing work, and is preserved

Worth saying plainly, because a review that only lists faults is a review that gets ignored:

- **`categories.path` as an `ltree`** was the right call and this proposal keeps it. Subtree queries
  are one index scan; the validator confirms the plan.
- **D-14's 13-value intent enum** is more complete than the brief's initial list (the brief starts
  with 9 and adds 5 later, reaching the same 13). The static table in the brief lists 9; §1's final
  list has 14 including "Resume / Work Profile", which the live enum does **not** have. That is a
  real gap — see Q7 below.
- **The styleguide's filter-placement rule** ("facets horizontal, long tail in a mobile drawer, no
  vertical rail on any viewport") is the same hierarchy this proposal encodes as `surface: bar | rail`,
  and the 3-facet bar budget is derived from it rather than invented.
- **D-04's money-as-string rule** is respected everywhere: the taxonomy stores no money at all except
  `salary_range` and `face_value`, both typed `currency`/`range` and both read through the existing
  money envelope.
- **`intent_price_rule()`** already encodes the price-per-intent truth table. The proposal's
  `listing_intents` table is the same table; §10 of the architecture doc says the trigger should read
  it rather than keep a second `values` list.

### Q7 (new, found during review) — "Resume / Work Profile" has no intent

The brief's final intent list (§1, 14 entries) includes **Resume / Work Profile**. The live enum has
13 and does not. Two options:

1. add `resume` as a 14th intent — it is genuinely not `service_wanted` (a service is a task, a
   resume is a person offering availability), and it needs its own category (`jobs.resumes`);
2. map it to `gig_wanted`, which is wrong in the way that matters: a resume is not a bid for one task.

**Recommendation: add the 14th intent and a `jobs.resumes` category.** It is one enum value, one
category and one attribute set (`experience_level`, `language_requirement`, `work_arrangement`) — all
of which already exist. It is listed here rather than quietly added because the enum is a **live
database type**, and changing it is a migration with a product decision attached.

---

## 9. Numbers this review changed its mind about

Recorded because a proposal that never revised itself was not reviewed.

| First draft | Revised | Why |
|---|---|---|
| 20 departments | 21 | Gigs had no home; Toys/Hobbies split from Collectibles |
| ~120 departments (per G3's plan) | 87 categories, 209 subcategories | "departments" in G3's memo meant what this proposal calls categories; 120 top-level departments is a list nobody scrolls |
| `size` as one attribute | two (`clothing_size`, `shoe_size_eu`) | a mixed facet is unusable (S06-style scenario fails immediately) |
| global unique label per locale | **not** unique | "Accessories" under Vehicles and under Fashion are both correct names; forcing uniqueness mints "Vehicle Accessories" |
| 5 filters in the bar | 3 | the styleguide's own rule; 5 pushes the grid below the fold at 1280px |
| one `filter_definitions` per attribute | a filter table *plus* a category mapping table | one attribute can be two filters (event date range + posted-since), and the mapping is what makes visibility data rather than logic |
| `conditions` as a free-text attribute | `single_select` with 7 options | free text produces "new", "New", "brand new" as three facets of one value |

---

## 10. Summary

**Ready:** the tree (317 rows), the attribute registry (87 typed attributes, 1,477 attachments), the
filter matrix (3,066 rows over 243 leaves), a D1-compatible schema that refuses 25 kinds of damage, an
API contract, and 125 passing assertions including 22 real listings and 10 executed filter scenarios.

**Blocked on two answers:** Q1 (is availability policy or a fifth axis) and Q2 (does `condition`
become nullable and price decompose). Both are one-paragraph decisions for Logan; neither is a design
question an agent should settle.

**Deliberately not done:** no migration written against the product, no D1 database touched, no
Worker deployed, no client component changed. The live database was read with `select` only.