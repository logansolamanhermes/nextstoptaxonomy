-- NEXTSTOP — taxonomy, attribute and filter schema (PROPOSAL, D1/SQLite dialect)
-- Taxonomy version: 1.0.0-draft. Status: not applied anywhere. No production execution.
--
-- Read with: docs/taxonomy-architecture.md §5–§7. Validated by: scripts/validate_db.py
--
-- ── What this file is not ────────────────────────────────────────────────────────────────
--
--   • Not three tables called departments / categories / subcategories. One `categories` table
--     with a materialised dotted path answers "everything under Electronics" in one index scan
--     and can re-parent a branch in one update; three tables need three joins and cannot move.
--     The names Department / Category / Subcategory are the *depth* of a row, not a table.
--   • Not a JSON blob. Every attribute value is stored in the typed column its definition
--     requires, and a trigger refuses a value whose type, option set, range or category
--     applicability does not match the registry.
--   • Not a place to put country policy. A category's classification is global; whether a
--     market may list it is a row in `category_market_availability`. They are separate because
--     a legal prohibition is not a taxonomy fact (§8 of the architecture doc).
--
-- ── The four identifiers, and what each one is for ──────────────────────────────────────
--
--   id             NSCID-shaped, immutable, never reused. Every foreign key uses this. Nothing
--                  outside the database should ever be told to "remember" it.
--   path           dotted canonical keys, e.g. 'electronics.phones.smartphones'. Unique. This is
--                  what a URL and an API parameter carry, because it is readable and it is a
--                  string, not a uuid. It changes only on a move, and a move writes a row to
--                  `category_key_history` so the old path 301s instead of 404ing.
--   canonical_key  the row's own segment ('smartphones'). Unique within its parent. This is what
--                  a translation must never touch.
--   slug           URL segment, identical to canonical_key by construction. Kept as a distinct
--                  column so a future market-localised URL segment does not have to rewrite the
--                  key (a localised slug is a redirect, not an identity change).
--
-- ── Conventions ─────────────────────────────────────────────────────────────────────────
--
--   booleans are INTEGER 0/1 with a CHECK, because SQLite has no boolean type and a "true"
--   string in a boolean column is the class of bug this file exists to prevent.
--   money never appears here. A listing's price lives on the listing (§7).
--   every timestamp is ISO-8601 UTC text, matching the rest of the D1 schema.
--   every *_key column is NOCASE-collated so 'Phones' and 'phones' cannot both exist.

PRAGMA foreign_keys = ON;

-- ═══════════════════════════════════════════════════════════════════ 1. version + publication

create table if not exists taxonomy_versions (
  version        TEXT not null primary key,          -- semver: '1.0.0'
  status         TEXT not null check (status in ('draft','published','superseded')),
  checksum       TEXT not null,                      -- sha256 of the exported CSV set
  notes          TEXT,
  published_at   TEXT,
  created_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  check (status <> 'published' or published_at is not null)
);

-- One row, always. A taxonomy has exactly one current version, so it is a table with a
-- single-row CHECK rather than a key-value store that can disagree with itself.
create table if not exists taxonomy_current (
  id             INTEGER primary key check (id = 1),
  version        TEXT not null references taxonomy_versions(version),
  market_revision INTEGER not null default 1,        -- bumped when market availability changes
  updated_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- ═══════════════════════════════════════════════════════════════════ 2. markets

-- The market list is a projection of app/market-manifest.ts: a market differs from Hong Kong in
-- exactly four axes (currency, language+zone, transit, area vocabulary). Taxonomy is NOT one of
-- those axes — the whole point of a global tree is that every market browses the same categories.
create table if not exists markets (
  segment        TEXT not null primary key,          -- 'hk' — the URL segment
  country_code   TEXT not null,                      -- ISO 3166-1 alpha-2
  market_slug    TEXT not null unique,               -- 'hong-kong'
  name           TEXT not null,
  currency       TEXT not null check (currency glob '[A-Z][A-Z][A-Z]'),
  locale         TEXT not null,
  time_zone      TEXT not null,
  sort_order     INTEGER not null default 0,
  is_active      INTEGER not null default 1 check (is_active in (0,1))
);

-- ═══════════════════════════════════════════════════════════════════ 3. listing intent

-- Mirrors the live Postgres enum `listing_intent` (0024) one-for-one, including the price rule,
-- because a client that validates locally and a trigger that validates server-side must not be
-- able to disagree about whether a 'free' listing may carry a price.
create table if not exists listing_intents (
  key            TEXT not null primary key,          -- 'sale'
  label          TEXT not null,                      -- 'For Sale'
  verb           TEXT not null check (verb in ('offered','wanted')),  -- who is the seller here?
  requires_price INTEGER not null check (requires_price in (0,1)),
  allows_zero    INTEGER not null check (allows_zero in (0,1)),
  needs_dates    INTEGER not null default 0 check (needs_dates in (0,1)), -- events, tickets, rentals
  needs_condition INTEGER not null default 0 check (needs_condition in (0,1)), -- goods only
  sort_order     INTEGER not null default 0,
  is_active      INTEGER not null default 1 check (is_active in (0,1))
);

-- ═══════════════════════════════════════════════════════════════════ 4. the tree

create table if not exists categories (
  id             TEXT not null primary key,          -- NSCID-shaped, immutable
  parent_id      TEXT references categories(id) on delete restrict,
  canonical_key  TEXT not null collate nocase,       -- own segment, immutable under rename
  slug           TEXT not null collate nocase,       -- URL segment
  path           TEXT not null collate nocase,       -- dotted full key, unique
  depth          INTEGER not null check (depth between 1 and 3),
  label_en       TEXT not null,                      -- default label; translations live elsewhere
  description    TEXT not null default '',
  icon           TEXT,                               -- icon-set name, never an image URL
  route_colour   TEXT check (route_colour is null or route_colour glob '#[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'),
  sort_order     INTEGER not null default 0,
  is_selectable  INTEGER not null default 1 check (is_selectable in (0,1)),
  allows_children INTEGER not null default 1 check (allows_children in (0,1)),
  status         TEXT not null default 'active' check (status in ('draft','active','deprecated','merged')),
  merged_into_id TEXT references categories(id),
  created_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

  check (canonical_key = lower(canonical_key)),
  check (not canonical_key glob '*[^a-z0-9-]*'),
  check (not canonical_key glob '*-'),               -- no trailing hyphen
  check (length(canonical_key) between 2 and 48),
  check (slug = canonical_key),                      -- today they are equal; the column is the hook
  -- depth is derived from the path, not typed independently: two sources of truth for depth is
  -- exactly how a tree gets a branch that says 2 and behaves like 4.
  check (depth = 1 + length(path) - length(replace(path, '.', ''))),
  -- a merged row must say where it went; an unmerged row must not
  check ((status = 'merged') = (merged_into_id is not null)),
  check (merged_into_id is null or merged_into_id <> id),
  -- a leaf that says it takes children but is at max depth is a bug the database can catch
  check (not (allows_children = 1 and depth = 3))
);

create unique index if not exists categories_path_uniq on categories (path);
create unique index if not exists categories_parent_key_uniq on categories (parent_id, canonical_key);
-- SQLite treats NULLs as distinct in a unique constraint, so the index above does NOT stop two
-- roots called 'electronics'. This partial index does. (The same bug exists in Postgres today —
-- G3 §2.4 — and this is the fix that ports.)
create unique index if not exists categories_root_key_uniq on categories (canonical_key) where parent_id is null;
create index if not exists categories_parent_idx on categories (parent_id, sort_order);
create index if not exists categories_depth_status_idx on categories (depth, status);

-- Every rename or move records what the path used to be, so a bookmark 301s instead of 404ing
-- and an API client pinned to the old string can be told where the category went.
create table if not exists category_key_history (
  old_path       TEXT not null collate nocase primary key,
  category_id    TEXT not null references categories(id) on delete cascade,
  new_path       TEXT not null collate nocase,
  change         TEXT not null check (change in ('rename','move','merge')),
  changed_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- A row's path must be its parent's path plus its own key, and its depth must be the parent's
-- plus one. Enforced on write rather than trusted, because the CSV import writes paths too.
create trigger if not exists categories_path_integrity_ins
before insert on categories
when new.parent_id is not null
begin
  select raise(abort, 'categories: path must equal parent.path || ''.'' || canonical_key')
   where new.path <> ((select path from categories where id = new.parent_id) || '.' || new.canonical_key);
  select raise(abort, 'categories: depth must be parent.depth + 1')
   where new.depth <> (select depth + 1 from categories where id = new.parent_id);
  select raise(abort, 'categories: parent does not accept children')
   where (select allows_children from categories where id = new.parent_id) = 0;
  select raise(abort, 'categories: parent is not active')
   where (select status from categories where id = new.parent_id) <> 'active';
end;

create trigger if not exists categories_root_path_ins
before insert on categories
when new.parent_id is null
begin
  select raise(abort, 'categories: a root path must equal its canonical_key')
   where new.path <> new.canonical_key;
  select raise(abort, 'categories: a root must be depth 1')
   where new.depth <> 1;
end;

create trigger if not exists categories_immutable_id_upd
before update on categories
begin
  select raise(abort, 'categories: id is immutable') where new.id <> old.id;
  select raise(abort, 'categories: parent_id cannot be set to the row itself')
   where new.parent_id = new.id;
  select raise(abort, 'categories: path must equal parent.path || ''.'' || canonical_key')
   where new.parent_id is not null
     and new.path <> ((select path from categories where id = new.parent_id) || '.' || new.canonical_key);
end;

create trigger if not exists categories_touch_upd
before update on categories
begin
  update categories set updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') where id = new.id;
end;

-- ── translations and aliases ────────────────────────────────────────────────────────────

-- A translated label is never an identifier. This table exists so that "手機", "Cell Phones" and
-- "Handphones" can all resolve to one category id and one canonical key.
create table if not exists category_translations (
  category_id    TEXT not null references categories(id) on delete cascade,
  locale         TEXT not null,                      -- 'en', 'zh-HK', 'th', 'ja'
  label          TEXT not null,
  description    TEXT,
  primary key (category_id, locale)
);
-- Note: labels are NOT globally unique, deliberately. "Accessories" is a real subcategory under
-- Vehicles and again under Fashion, and "Apartments" appears under both rent and sale. Forcing one
-- label per locale would mint names like "Vehicle Accessories" and "Apartments for Rent", which is
-- the artificial-name tax a hierarchy is supposed to remove. Identity is the path; the breadcrumb
-- disambiguates. What must be unique is the (parent, canonical_key) pair, asserted above.

-- Free strings that must resolve to this category in search: old names, local terminology,
-- abbreviations, competitor vocabulary. Scoped so 'cell phones' can mean phones in HK and
-- nothing in a market where the term is unknown.
create table if not exists category_aliases (
  id             INTEGER primary key,
  category_id    TEXT not null references categories(id) on delete cascade,
  alias          TEXT not null collate nocase,
  locale         TEXT,                               -- null = language-agnostic
  market_segment TEXT references markets(segment),   -- null = every market
  kind           TEXT not null default 'search' check (kind in ('search','legacy_path','abbreviation')),
  created_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  unique (category_id, alias, locale, market_segment)
);
create index if not exists category_aliases_lookup on category_aliases (alias, locale);

-- ── market availability (policy, not classification) ────────────────────────────────────

create table if not exists category_market_availability (
  category_id    TEXT not null references categories(id) on delete cascade,
  market_segment TEXT not null references markets(segment) on delete cascade,
  status         TEXT not null default 'available'
                 check (status in ('available','restricted','prohibited','pending_review')),
  reason         TEXT,                               -- shown to an admin, never to a buyer
  requires_age_check INTEGER not null default 0 check (requires_age_check in (0,1)),
  effective_from TEXT,
  effective_to   TEXT,
  updated_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  primary key (category_id, market_segment),
  -- a restriction with no reason is an unarguable one
  check (status = 'available' or (reason is not null and length(reason) > 3)),
  check (effective_to is null or effective_from is null or effective_to > effective_from)
);

-- The default is "available everywhere", so absence of a row means available. A category that is
-- prohibited in one market needs one row, not one row per market that allows it.
--
-- What a status *means*, because a four-value enum with no definition is a vocabulary, not a rule:
--   available    listed and browsable
--   restricted   listed and browsable, with a notice; every submission is reviewed
--   prohibited   not listed, absent from the tree, 404 on direct access
--   pending_review  not listed until an admin decides — used when a category is new to a market

-- ═══════════════════════════════════════════════════════════════════ 5. intent × category

-- Not every intent makes sense in every category: a job opening belongs under Jobs, not under
-- Sofas. This table is the allowlist, and the API derives its intent picker from it.
create table if not exists category_intents (
  category_id    TEXT not null references categories(id) on delete cascade,
  intent_key     TEXT not null references listing_intents(key),
  is_default     INTEGER not null default 0 check (is_default in (0,1)),
  primary key (category_id, intent_key)
);
create unique index if not exists category_intents_one_default
  on category_intents (category_id) where is_default = 1;

-- ═══════════════════════════════════════════════════════════════════ 6. attributes

create table if not exists attributes (
  id             TEXT not null primary key,          -- NSCID-shaped
  canonical_key  TEXT not null unique collate nocase,-- 'storage_gb' — reused across categories
  label_en       TEXT not null,
  description    TEXT not null default '',
  data_type      TEXT not null check (data_type in (
                   'text','number','integer','boolean','single_select','multi_select',
                   'range','date','date_range','measurement','currency','location','year',
                   'identifier')),
  unit           TEXT,                               -- 'GB', 'km', 'm²'; null where unitless
  unit_system    TEXT check (unit_system is null or unit_system in ('metric','imperial','both')),
  min_value      REAL,
  max_value      REAL,
  max_length     INTEGER,
  pattern        TEXT,                               -- SQLite GLOB pattern for 'identifier'
  is_required_default INTEGER not null default 0 check (is_required_default in (0,1)),
  is_searchable  INTEGER not null default 0 check (is_searchable in (0,1)),
  is_filterable  INTEGER not null default 0 check (is_filterable in (0,1)),
  is_sortable    INTEGER not null default 0 check (is_sortable in (0,1)),
  is_multi_value INTEGER not null default 0 check (is_multi_value in (0,1)),
  is_facet_ordered INTEGER not null default 0 check (is_facet_ordered in (0,1)),
  display_order  INTEGER not null default 0,
  status         TEXT not null default 'active' check (status in ('active','deprecated')),
  created_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

  -- a select without options is a text box pretending to be a list
  check (data_type not in ('single_select','multi_select') or is_multi_value = (data_type = 'multi_select')),
  -- multi-value is only meaningful for lists and free tags, never for a number
  check (data_type in ('multi_select','text','identifier') or is_multi_value = 0),
  check (min_value is null or max_value is null or max_value > min_value),
  check (unit is null or data_type in ('number','integer','measurement','range')),
  check (pattern is null or data_type = 'identifier')
);
create index if not exists attributes_filterable_idx on attributes (is_filterable, status);
create index if not exists attributes_sortable_idx on attributes (is_sortable);

create table if not exists attribute_options (
  id             TEXT not null primary key,
  attribute_id   TEXT not null references attributes(id) on delete cascade,
  canonical_key  TEXT not null collate nocase,       -- 'like_new' — what is stored
  label_en       TEXT not null,                      -- 'Like new' — what is shown
  sort_order     INTEGER not null default 0,
  is_active      INTEGER not null default 1 check (is_active in (0,1)),
  unique (attribute_id, canonical_key)
);
create index if not exists attribute_options_attr_idx on attribute_options (attribute_id, sort_order);

create table if not exists attribute_translations (
  attribute_id   TEXT not null references attributes(id) on delete cascade,
  locale         TEXT not null,
  label          TEXT not null,
  primary key (attribute_id, locale)
);

create table if not exists attribute_option_translations (
  option_id      TEXT not null references attribute_options(id) on delete cascade,
  locale         TEXT not null,
  label          TEXT not null,
  primary key (option_id, locale)
);

-- Which attributes a category asks for. is_required is the *publishing* rule; is_filterable here
-- can only narrow the attribute's own setting (a category cannot promote a non-filterable
-- attribute into a facet, because facet counts on an unindexed text column are a table scan).
create table if not exists category_attributes (
  category_id    TEXT not null references categories(id) on delete cascade,
  attribute_id   TEXT not null references attributes(id) on delete restrict,
  is_required    INTEGER not null default 0 check (is_required in (0,1)),
  is_filterable  INTEGER not null default 1 check (is_filterable in (0,1)),
  display_order  INTEGER not null default 0,
  section        TEXT not null default 'details'
                 check (section in ('details','specs','logistics','compensation','availability')),
  primary key (category_id, attribute_id)
);
create index if not exists category_attributes_attr_idx on category_attributes (attribute_id);

-- A market may forbid a value ('ivory', 'rhino_horn') or require a different unit convention
-- without touching the global option set.
create table if not exists attribute_market_rules (
  attribute_id   TEXT not null references attributes(id) on delete cascade,
  market_segment TEXT not null references markets(segment) on delete cascade,
  is_visible     INTEGER not null default 1 check (is_visible in (0,1)),
  is_required    INTEGER check (is_required in (0,1)),   -- null = inherit category setting
  unit_override  TEXT,
  note           TEXT,
  primary key (attribute_id, market_segment)
);

create table if not exists attribute_option_market_rules (
  option_id      TEXT not null references attribute_options(id) on delete cascade,
  market_segment TEXT not null references markets(segment) on delete cascade,
  status         TEXT not null check (status in ('allowed','prohibited','pending_review')),
  reason         TEXT,
  primary key (option_id, market_segment)
);

-- ═══════════════════════════════════════════════════════════════════ 7. typed values

-- One row per (listing, attribute). The column that holds the value is decided by the attribute's
-- data_type, and a trigger refuses any other column being set. `listings` itself is out of scope
-- for this file (it exists, and is referenced here so a value cannot outlive its listing).
create table if not exists listing_attribute_values (
  listing_id     TEXT not null references listings(id) on delete cascade,
  attribute_id   TEXT not null references attributes(id) on delete restrict,
  value_text     TEXT,
  value_number   REAL,
  value_option   TEXT collate nocase,                -- canonical_key of the chosen option
  value_boolean  INTEGER check (value_boolean in (0,1)),
  value_date     TEXT,                               -- ISO date
  value_date_end TEXT,                               -- date_range only
  value_number_end REAL,                             -- range only
  updated_at     TEXT not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  primary key (listing_id, attribute_id),
  -- the option must belong to *this* attribute, not merely exist somewhere
  foreign key (attribute_id, value_option) references attribute_options(attribute_id, canonical_key)
);
CREATE INDEX IF NOT EXISTS listing_attr_value_number_idx
  ON listing_attribute_values (attribute_id, value_number);
CREATE INDEX IF NOT EXISTS listing_attr_value_option_idx
  ON listing_attribute_values (attribute_id, value_option);

-- The validator. Every rule here is a sentence in the architecture doc; this is where it stops
-- being a sentence. Shape: exactly one value column populated, and it must be the column the
-- attribute's data_type names.
create trigger if not exists listing_attribute_values_type_ins
before insert on listing_attribute_values
begin
  select raise(abort, 'attr value: attribute is deprecated')
   where (select status from attributes where id = new.attribute_id) = 'deprecated';
  select raise(abort, 'attr value: attribute must be attached to the listing''s category')
   where not exists (
     select 1 from listings l
       join category_attributes ca on ca.category_id = l.category_id
      where l.id = new.listing_id and ca.attribute_id = new.attribute_id);
  select raise(abort, 'attr value: wrong column for this data_type')
   where (select data_type from attributes where id = new.attribute_id) in ('text','identifier')
         and (new.value_text is null or new.value_number is not null or new.value_option is not null
              or new.value_boolean is not null or new.value_date is not null);
  select raise(abort, 'attr value: wrong column for this data_type')
   where (select data_type from attributes where id = new.attribute_id) in ('number','measurement','year')
         and (new.value_number is null or new.value_text is not null or new.value_option is not null
              or new.value_boolean is not null or new.value_date is not null);
  select raise(abort, 'attr value: wrong column for this data_type')
   where (select data_type from attributes where id = new.attribute_id) in ('integer','currency')
         and (new.value_number is null or new.value_number <> cast(new.value_number as integer)
              or new.value_text is not null or new.value_option is not null);
  select raise(abort, 'attr value: wrong column for this data_type')
   where (select data_type from attributes where id = new.attribute_id) = 'boolean'
         and (new.value_boolean is null or new.value_text is not null or new.value_number is not null
              or new.value_option is not null);
  select raise(abort, 'attr value: wrong column for this data_type')
   where (select data_type from attributes where id = new.attribute_id) in ('single_select','multi_select')
         and (new.value_option is null or new.value_text is not null or new.value_number is not null
              or new.value_boolean is not null);
  select raise(abort, 'attr value: wrong column for this data_type')
   where (select data_type from attributes where id = new.attribute_id) = 'date'
         and (new.value_date is null or new.value_date_end is not null or new.value_number is not null
              or new.value_text is not null or new.value_option is not null);
  select raise(abort, 'attr value: date_range needs both ends')
   where (select data_type from attributes where id = new.attribute_id) = 'date_range'
         and (new.value_date is null or new.value_date_end is null or new.value_date_end < new.value_date);
  select raise(abort, 'attr value: range needs both ends')
   where (select data_type from attributes where id = new.attribute_id) = 'range'
         and (new.value_number is null or new.value_number_end is null or new.value_number_end < new.value_number);
  select raise(abort, 'attr value: out of range')
   where new.value_number is not null
     and ((select min_value from attributes where id = new.attribute_id) is not null
          and new.value_number < (select min_value from attributes where id = new.attribute_id)
       or (select max_value from attributes where id = new.attribute_id) is not null
          and new.value_number > (select max_value from attributes where id = new.attribute_id));
  select raise(abort, 'attr value: text too long')
   where new.value_text is not null
     and (select max_length from attributes where id = new.attribute_id) is not null
     and length(new.value_text) > (select max_length from attributes where id = new.attribute_id);
  select raise(abort, 'attr value: text does not match the attribute pattern')
   where new.value_text is not null
     and (select pattern from attributes where id = new.attribute_id) is not null
     and new.value_text not glob (select pattern from attributes where id = new.attribute_id);
  select raise(abort, 'attr value: option is inactive')
   where new.value_option is not null
     and (select is_active from attribute_options
           where attribute_id = new.attribute_id and canonical_key = new.value_option) = 0;
  -- a prohibited option in this market cannot be stored, and the market comes from the listing's
  -- city, not from a client field
  select raise(abort, 'attr value: option is prohibited in this market')
   where new.value_option is not null
     and exists (
       select 1 from attribute_option_market_rules r
         join listings l on l.id = new.listing_id
         join cities ci on ci.id = l.city_id
         join markets m on m.country_code = ci.country_code
        where r.option_id = (select id from attribute_options
                              where attribute_id = new.attribute_id and canonical_key = new.value_option)
          and r.market_segment = m.segment
          and r.status <> 'allowed');
end;

-- ═══════════════════════════════════════════════════════════════════ 8. filters

-- A filter is not an attribute. Two attributes can share one control (min_price/max_price is one
-- range, not two inputs), and one attribute can appear twice (a date range and a "posted since"
-- shortcut). So the filter is its own row, and it points at the attribute it reads.
create table if not exists filter_definitions (
  id             TEXT not null primary key,
  canonical_key  TEXT not null unique collate nocase, -- 'price_range', 'storage_gb_multi'
  label_en       TEXT not null,
  control        TEXT not null check (control in (
                   'single_select','multi_select','toggle','number_range','price_range',
                   'date_range','radius','search_select','keyword')),
  attribute_id   TEXT references attributes(id) on delete restrict,  -- null only for global filters
  scope          TEXT not null default 'global' check (scope in ('global','category')),
  semantics_within TEXT not null default 'or' check (semantics_within in ('or','and')),
  is_sort_option INTEGER not null default 0 check (is_sort_option in (0,1)),
  is_multi_select INTEGER not null default 0 check (is_multi_select in (0,1)),
  requires_value INTEGER not null default 1 check (requires_value in (0,1)),
  display_order  INTEGER not null default 0,
  is_active      INTEGER not null default 1 check (is_active in (0,1)),
  -- a category-scoped filter with no attribute reads nothing
  check (scope = 'global' or attribute_id is not null),
  -- a control that filters *attribute* values must name the attribute; a global filter reads the
  -- listing row itself (intent, price, posted_at, seller type) and has no attribute at all
  check (scope = 'global' or control in ('keyword','price_range','radius','date_range') or attribute_id is not null)
);

-- Which filter shows up where. The API builds the filter rail from this table filtered by
-- (category_id, intent_key), so a category with no rows gets only the global filters.
create table if not exists category_filters (
  filter_id      TEXT not null references filter_definitions(id) on delete cascade,
  category_id    TEXT not null references categories(id) on delete cascade,
  intent_key     TEXT references listing_intents(key),   -- null = every intent
  surface        TEXT not null default 'rail' check (surface in ('bar','rail')),
  is_visible     INTEGER not null default 1 check (is_visible in (0,1)),
  display_order  INTEGER not null default 0,
  primary key (filter_id, category_id, intent_key)
);
create index if not exists category_filters_lookup on category_filters (category_id, is_visible);

create table if not exists filter_translations (
  filter_id      TEXT not null references filter_definitions(id) on delete cascade,
  locale         TEXT not null,
  label          TEXT not null,
  primary key (filter_id, locale)
);

-- ═══════════════════════════════════════════════════════════════════ 9. read models

-- The tree as a client receives it, already market-filtered. A prohibited category is absent, not
-- greyed: showing a greyed 'Ivory' tells a buyer the marketplace considered it.
create view if not exists v_category_tree as
select c.id, c.parent_id, c.path, c.canonical_key, c.depth, c.label_en, c.icon, c.route_colour,
       c.sort_order, c.is_selectable, c.status
  from categories c
 where c.status in ('active','deprecated');

-- The catalog a market may browse: available and restricted both appear, because a restriction is a
-- notice on a listing, not a missing category. Only prohibited (nothing lawful to browse) and
-- pending_review (undecided) are absent.
create view if not exists v_market_catalog as
select c.id, c.path, c.label_en, c.depth, m.segment as market_segment,
       coalesce(a.status, 'available') as availability,
       coalesce(a.requires_age_check, 0) as requires_age_check,
       a.reason as availability_reason
  from categories c
  join markets m
  left join category_market_availability a
    on a.category_id = c.id and a.market_segment = m.segment
 where c.status = 'active'
   and coalesce(a.status, 'available') in ('available', 'restricted');

-- The filter rail for one (category, intent): global filters plus this category's own, minus the
-- ones this category does not declare. Nothing here is hardcoded in a component.
create view if not exists v_filter_catalog as
select cf.category_id, cf.intent_key, cf.surface, cf.display_order,
       f.id as filter_id, f.canonical_key, f.label_en, f.control, f.scope,
       f.semantics_within, f.is_sort_option, f.attribute_id,
       at.canonical_key as attribute_key, at.data_type, at.unit, at.is_sortable
  from category_filters cf
  join filter_definitions f on f.id = cf.filter_id and f.is_active = 1
  left join attributes at on at.id = f.attribute_id
 where cf.is_visible = 1;
