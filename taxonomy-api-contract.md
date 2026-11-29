# NEXTSTOP — taxonomy API contract

**Status: proposal for approval. No endpoint in this document exists.** The only taxonomy endpoint
live today is `GET /api/v1/categories`, which returns a flat tree with `key = uuid` and no attributes,
intents, filters or market scoping. §9 lists exactly what is wrong with it, so this document does not
claim to describe the present.

Every response follows the existing envelope (`app/api-contract.ts`): `{ data, meta }` where `meta`
carries `next_cursor`, `total`, `generated_at`, `market`, `api_version`. Errors are the existing
typed shape `{ error: { code, message, fields?, request_id } }`. Nothing here invents a second
convention — a taxonomy endpoint that returned a bare array would be the one endpoint a client has to
special-case.

---

## 1. The four rules this contract encodes

1. **The market is in the path.** `/api/v1/hk/...`, matching D-25 and the website's own URLs. A
   category's *availability* differs by market; its *identity* does not, so the same `path` string
   is valid in every market that offers it.
2. **Category identity is the canonical path** — `electronics.phones.smartphones`. Not a uuid, not
   a translated label, not a slug that changes when a label is renamed. It is stable across
   translation and across markets.
3. **Intent is a filter, never a route.** No `/api/v1/hk/sale/electronics/...`. One feed, filtered.
4. **Filters are metadata, not client logic.** The client asks "what filters does this category have
   for this intent" and renders the answer. A hardcoded facet in a component is the bug this
   contract exists to remove.

---

## 2. `GET /api/v1/:market/categories`

The department → category → subcategory tree, already filtered for the market.

**Query parameters**

| name | default | notes |
|---|---|---|
| `depth` | `3` | `1` for the department chooser on mobile, `2` for a fast category picker |
| `intent` | — | return only categories that accept this intent |
| `locale` | market locale | label language; falls back to `en` |
| `include` | `counts` | `counts` adds an active-listing count per node; omit for a cached static tree |

**200**

```json
{
  "data": [
    {
      "id": "M4MQ6SBXSF",
      "path": "electronics",
      "label": "Electronics",
      "icon": "cpu",
      "colour": "#526bff",
      "selectable": false,
      "intents": ["sale", "free", "wanted", "rent"],
      "count": 1284,
      "children": [
        {
          "id": "W5XHFZJZEY",
          "path": "electronics.phones",
          "label": "Phones",
          "icon": "smartphone",
          "selectable": true,
          "intents": ["sale", "free", "wanted", "rent"],
          "count": 412,
          "children": [
            { "id": "F4EBN46FF7", "path": "electronics.phones.smartphones", "label": "Smartphones",
              "icon": "smartphone", "selectable": true, "intents": ["sale","free","wanted","rent"],
              "count": 318, "children": [] }
          ]
        }
      ]
    }
  ],
  "meta": {
    "next_cursor": null,
    "generated_at": "2026-11-29T09:14:02Z",
    "market": { "slug": "hong-kong", "city": "hong-kong", "country_code": "HK",
                "currency": "HKD", "timezone": "Asia/Hong_Kong", "locale": "en-HK" },
    "api_version": "v1"
  }
}
```

Rules the response obeys:

- A department is `selectable: false` — it is a doorway. A client that renders it as a listing
  target is rendering something the server said not to.
- A category whose subcategories are all hidden in this market appears with `children: []` and
  `selectable: true`; it is a leaf here even though it is depth 2 globally. The client must read
  `children`, not `path` depth, to decide whether to open a chooser.
- `count` is a listing count for this market only. Under 1,000 rows it is a `group by` on an index;
  above that it moves to a maintained counter and the field is marked `"count_stale_seconds": 300`.
- Cache: `public, max-age=300, stale-while-revalidate=3600` for the tree without counts;
  `private, max-age=30` with counts.

**404** if the market segment is unknown. **`400 unknown_intent`** if `intent` is not a defined intent.

---

## 3. `GET /api/v1/:market/categories/:path`

One node, with everything needed to render its landing page.

`path` is the dotted canonical path, URL-encoded in a path segment. `/api/v1/hk/categories/electronics.phones`
and the web route `/hk/c/electronics/phones` address the same node; the API accepts both the dotted
path and the slash form and answers with the canonical dotted one.

**200**

```json
{
  "data": {
    "id": "W5XHFZJZEY",
    "path": "electronics.phones",
    "label": "Phones",
    "description": "Handsets and the things that plug into them.",
    "ancestry": [
      { "path": "electronics", "label": "Electronics" }
    ],
    "selectable": true,
    "intents": ["sale", "free", "wanted", "rent"],
    "default_intent": "sale",
    "children": [ … ],
    "attributes": [
      { "key": "brand", "label": "Brand", "type": "text", "required": false,
        "unit": null, "max_length": 64 },
      { "key": "storage_gb", "label": "Storage", "type": "number", "required": false,
        "unit": "GB", "min": 4, "max": 8192 },
      { "key": "condition", "label": "Condition", "type": "single_select", "required": true,
        "options": [ { "key": "new", "label": "New" }, … ] }
    ],
    "filters": [ … the same shape as §5 … ],
    "translations_available": ["en", "zh-HK"]
  },
  "meta": { … }
}
```

**`301`** with `Location` when `path` is a retired path in `category_key_history` — the payload is the
new path. A client that does not follow redirects gets the answer from `GET /api/v1/:market/categories/resolve?path=…`
(§4) instead; the redirect exists so a bookmark keeps working.

**404** when the path is unknown *or* prohibited in this market. The two are deliberately the same
response: a 403 for "prohibited" tells a scraper which categories a market considers sensitive.

---

## 4. `GET /api/v1/:market/categories/resolve?q=…&locale=…`

Free text to a category. This is the endpoint a search box calls on every keystroke, and the one an
old link uses.

Matches, in this order: exact canonical path → exact alias → exact label → label prefix → alias
prefix → fuzzy (trigram, minimum score 0.55). A fuzzy match is labelled so the UI can say "did you
mean".

```json
{
  "data": [
    { "path": "electronics.phones.smartphones", "label": "Smartphones", "confidence": 1.0,
      "match": "exact_alias", "matched_on": "cell phones" },
    { "path": "electronics.phones", "label": "Phones", "confidence": 0.62,
      "match": "fuzzy", "matched_on": "phone" }
  ],
  "meta": { … }
}
```

- `match` is one of `exact_path | exact_alias | exact_label | label_prefix | alias_prefix | fuzzy`.
- A fuzzy result carries `"needs_confirmation": true`; the client must not auto-navigate on it.
- Results are market-filtered: a category prohibited in this market is not resolved to.
- Cache: `public, max-age=60`.

---

## 5. `GET /api/v1/:market/categories/:path/filters?intent=sale`

**The endpoint that replaces the hardcoded facet list.** It returns only the filters that apply to
this category and intent, in display order, with their control type, their options (with counts for
the current result set), and their semantics.

```json
{
  "data": {
    "category": "electronics.phones.smartphones",
    "intent": "sale",
    "filters": [
      { "key": "keyword", "label": "Keyword", "control": "keyword", "surface": "bar",
        "semantics": "and" },
      { "key": "price_range", "label": "Price", "control": "price_range", "surface": "bar",
        "semantics": "and", "currency": "HKD", "min": 120, "max": 9800, "step": 50 },
      { "key": "brand", "label": "Brand", "control": "search_select", "surface": "bar",
        "semantics": "or", "attribute": "brand",
        "options": [ { "key": "apple", "label": "Apple", "count": 41 },
                     { "key": "samsung", "label": "Samsung", "count": 28 },
                     { "key": "sony", "label": "Sony", "count": 6 } ],
        "truncated": true, "total_options": 34 },
      { "key": "storage_gb", "label": "Storage", "control": "number_range", "surface": "rail",
        "semantics": "and", "attribute": "storage_gb", "unit": "GB",
        "buckets": [ { "key": "64", "label": "64 GB", "count": 11 },
                     { "key": "128", "label": "128 GB", "count": 34 },
                     { "key": "256", "label": "256 GB", "count": 52 },
                     { "key": "512", "label": "512 GB", "count": 19 } ] },
      { "key": "condition", "label": "Condition", "control": "multi_select", "surface": "rail",
        "semantics": "or", "attribute": "condition",
        "options": [ { "key": "new", "label": "New", "count": 3 },
                     { "key": "like_new", "label": "Like new", "count": 47 }, … ] },
      { "key": "location_radius", "label": "Distance", "control": "radius", "surface": "rail",
        "semantics": "and", "requires_point": true, "options": [1, 2, 5, 10] },
      { "key": "posted_within", "label": "Date listed", "control": "single_select", "surface": "rail",
        "options": [ { "key": "24h", "label": "Last 24 hours" },
                     { "key": "7d", "label": "Last 7 days" },
                     { "key": "30d", "label": "Last 30 days" } ] },
      { "key": "sort", "label": "Sort", "control": "single_select", "surface": "bar",
        "options": [ { "key": "newest", "label": "Newest" },
                     { "key": "price_asc", "label": "Price: low to high" },
                     { "key": "price_desc", "label": "Price: high to low" },
                     { "key": "nearest", "label": "Nearest", "requires_point": true } ] }
    ]
  },
  "meta": { … }
}
```

- A filter with **no applicable options is omitted**, not returned empty. That is the "hide it" rule
  from the brief, implemented rather than described.
- `count` is a facet count for the *current* result set with the other filters applied, so a buyer
  never clicks a value that yields nothing. Computing it costs one grouped query per facet; if the
  result set exceeds a configured ceiling the counts are omitted and `"counts_omitted": true` is
  returned rather than a number that is wrong.
- Cache: `private, max-age=30` when counts are requested; `public, max-age=300` without.

---

## 6. `GET /api/v1/:market/listings?category=…&intent=…&filter…`

The existing feed, extended with the filters this contract defines. Backward compatible: every
parameter already in use keeps its meaning.

| parameter | form | example |
|---|---|---|
| `category` | canonical path, `include_descendants` default true | `electronics.phones` |
| `intent` | repeatable | `intent=sale&intent=free` |
| `a.brand` | attribute filter, repeatable = OR within the attribute | `a.brand=Apple&a.brand=Sony` |
| `a.storage_gb` | range | `a.storage_gb=256..512` |
| `a.condition` | repeatable option | `a.condition=like_new` |
| `a.pet_allowed` | boolean | `a.pet_allowed=true` |
| `a.event_dates` | date range | `a.event_dates=2026-12-01..2026-12-31` |
| `min_price` / `max_price` | number, in the market currency | `min_price=2000` |
| `posted_within` | `24h \| 7d \| 30d` | `posted_within=7d` |
| `near` | `lng,lat` | `near=114.1853,22.2802` |
| `radius` | km, requires `near` or `station` | `radius=2` |
| `sort` | `newest \| price_asc \| price_desc \| nearest` | `sort=nearest` |
| `cursor` | opaque, HMAC-signed | |

Rules:

- **Unknown attribute parameter → `400 unknown_filter`** with the list of filters this category
  accepts. Silently ignoring it returns a page that ignores what the buyer asked for.
- **`sort=nearest` without a point → `400 point_required`** (already the live behaviour in
  `/api/v1/listings`, kept).
- **All parameters are preserved in `next_cursor`** except `cursor` itself; the cursor carries the
  filter hash and the server refuses a cursor whose filter hash disagrees with the query string
  (`400 invalid_cursor`). That is what stops page 3 of one search appearing under another.
- Multi-select within one attribute is **OR**; separate attributes are **AND**. The one deliberate
  exception is a range, which is a single attribute with two bounds and is neither.

**200** — the existing `ApiListingSummary` items, plus, on request (`include=filters`), an `applied`
block echoing the filters the server actually applied. An echo is how a client discovers that the
server dropped a parameter it could not honour — without it, a UI shows a chip for a filter that
does nothing.

---

## 7. `GET /api/v1/:market/attributes/:key`

The attribute definition, for the publish wizard and the CSV importer. Same body as one item of
`categories/:path` → `attributes`, plus the category list it attaches to and its validation rules.

```json
{
  "data": {
    "key": "storage_gb", "label": "Storage", "type": "number", "unit": "GB",
    "min": 4, "max": 8192, "required_in": ["electronics.phones.smartphones", …],
    "searchable": false, "filterable": true, "sortable": true, "multi": false,
    "validation": { "integer_only": false, "max_length": null }
  },
  "meta": { … }
}
```

`intents` on an attribute is advisory; the **category** decides which intents exist, and the
attribute decides whether it is required for them. A publish form that asks for mileage on a
`service_offered` intent is a bug in the client, and `POST` refuses it (§8).

---

## 8. `POST /api/v1/:market/listings` — validation contract

The publish path. Only the taxonomy-relevant part is specified here.

```json
{
  "category": "electronics.phones.smartphones",
  "intent": "sale",
  "price": { "amount": "6800.00", "currency": "HKD", "kind": "fixed" },
  "attributes": {
    "brand": "Apple",
    "storage_gb": 256,
    "condition": "like_new",
    "connectivity": ["bluetooth", "wifi"]
  }
}
```

Server checks, in this order, each of which returns a typed error naming the field:

1. `category` resolves in this market and is `selectable` → else `400 not_a_listing_category`.
2. Category is not `prohibited` in this market → else `403 policy_blocked`.
3. `intent` is in that category's `category_intents` → else `400 intent_not_allowed`.
4. Every submitted attribute key is attached to that category → else `400 unknown_attribute`.
5. Every value matches its declared type, option set, bounds and pattern → else `400 validation_failed`
   with `fields[]`.
6. Every attribute whose `is_required` is set for this category **and** this intent is present →
   else `400 validation_failed`, one field per missing attribute.
7. `condition` is present when the intent requires it (`sale`, `free`, `rent`) and absent
   otherwise — the same rule the live `intent_price_rule` trigger applies to price.

The response is `201` with the created listing's summary and the same `attributes` echoed back as
stored, so a client that sent `"256"` for a number learns it was stored as `256`.

---

## 9. What is live today, and what this changes

Measured on this host, not assumed:

| Thing | Live today | This contract |
|---|---|---|
| `GET /api/v1/categories` | returns 33 nodes, `key` is the **uuid**, no intents, no attributes, no counts, no market scoping | path-keyed, market-scoped, intents, optional counts |
| Category tree depth | 3 levels exist in the database (8 / 25 / 43) | same tree, 21 / 87 / 209 proposed |
| Attributes | 11 definitions, **0 values in use by any listing** | 87 definitions, typed storage enforced by trigger |
| Facets | hardcoded in `premium-category.tsx`: `const BRANDS = ["Apple","Samsung",…]`, and `CATEGORY_ATTRIBUTES` in `premium-listing.tsx` keyed by **English label** (`"Electronics"`, `"Home & Living"`) | served by `categories/:path/filters`; both constants deleted |
| Filter params accepted | `category`, `q`, `min_price`, `max_price`, `station`, `radius`, `sort` | plus `intent` and `a.<attribute>` |
| `intent` in the API | `summaryFromCard` hardcodes `intent: "for_sale"` with the comment "until listings carry an intent column" — the column exists (0024) and all 18 rows say `sale` | read from the row |
| Category in the URL | `/hk/c/electronics/phones` (slash form) | unchanged; the API accepts both forms |

**The `key = uuid` detail is the one that matters most.** A uuid cannot be written in a CSV, cannot
be reviewed in a pull request, and changes on every seed. The 43 subcategories in the live database
have slugs that were never exposed as an API key, so moving to `path` is additive, not breaking —
`key` stays for one release with the same value, `path` is added, and 2.0 drops `key`.

---

## 10. Deliberately not in this contract

- **A write/admin API for taxonomy.** Taxonomy changes ship as a versioned migration with a checksum
  and a review, not as `POST /categories`. An admin UI that can mint categories live is how a tree
  gets a `Test` department nobody can delete.
- **Cross-market comparison endpoints.** Comparing HKD and SGD listings in one response means either
  a conversion (D-04 forbids storing one) or a client that adds two currencies. Neither is worth it
  before there is demand.
- **A GraphQL taxonomy type.** The GraphQL layer over this repository exists for client-shaped reads;
  taxonomy is a handful of documents that are the same shape for every client, and REST caches them
  at the edge. Adding a second transport here would be work with no reader.
- **Search endpoint changes.** `/api/v1/search` semantics are specified in the styleguide and
  are a separate decision; this contract only guarantees that `category` and `a.*` are the parameter
  names search will use too.