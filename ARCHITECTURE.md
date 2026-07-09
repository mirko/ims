# IMS gen2 - architecture notes

This document records the review of the original code base ("gen1", kept on
the `master` branch) and the decisions behind the rewrite on this branch.
Date of review: 2026-07-04.

## Framework choice: Pyramid stays

gen1 was built on Pyramid, and the question was whether that is still a
sound choice. It is: Pyramid 2.1 was released on 2026-03-11, supports
Python 3.10-3.14 and is classified "Development Status: 6 - Mature" on
PyPI. Development is slow but deliberate - the framework is feature-complete
rather than abandoned. For a small, self-hosted, form-plus-JSON application
there is no technical reason to pay the migration cost to Flask, FastAPI or
Django; the things that were wrong with gen1 were wrong independently of the
framework. See:

- <https://pypi.org/project/pyramid/>
- <https://docs.pylonsproject.org/projects/pyramid/en/latest/whatsnew-2.1.html>

## What was wrong in gen1, and what gen2 does instead

### Security

| gen1 | gen2 |
|---|---|
| Session and authentication secrets hard-coded in `__init__.py` | Secrets from the ini file (development) or environment variables `IMS_AUTH_SECRET` / `IMS_SESSION_SECRET` (production); the app refuses to start without them |
| Passwords hashed with a single unsalted SHA-512 round | Argon2id via `argon2-cffi` (per-hash salt, memory-hard) |
| `GET /json/clients` returned **every user's** clients; `PUT /json/client/{id}` did not check ownership; gen1's own braindump.txt lists this as an open problem | Every query filters on the authenticated user id; cross-user access returns 404 (verified by tests) |
| `REST_User.update` compared user ids with `is not`, which is an identity check on integers and therefore unreliable | Plain value comparison; username uniqueness checked |
| Cross-site request forgery (CSRF) checked manually in exactly two views, with a homegrown single-use token dance | `config.set_default_csrf_options(require_csrf=True)`: every state-changing request must carry the session token |
| Jinja2 page templates lived inside the `static/` directory and were served as downloadable files | Templates live in `ims/templates/`, outside any static view |
| Deny-by-default missing: views without an explicit permission were public | `config.set_default_permission("view")`; public views must opt out explicitly |

### Correctness

| gen1 | gen2 |
|---|---|
| Money stored as `Float` | `Numeric(12, 2)` / `decimal.Decimal` end to end; JSON serialises amounts as strings |
| `default=datetime.now(tzutc())` evaluated **once at import time**, so every row got the process start time | Callable defaults (`default=utcnow`); all timestamps naive UTC |
| `UniqueConstraint(number, draft)` declared inside the class body never reached the schema (gen1 comment: "THIS IS IMPORTANT!") | Partial unique index on `(user_id, number)` where `draft = false`, present in schema and migration |
| Invoice creation: `DBSession.add(invoice)` sat in an unreachable `else:` branch after `return`; invoices were persisted only as a side effect of the relationship backref cascade | Explicit pipeline: validate, build transient object, render, `add()`, `flush()`; previews never touch the session |
| Periodic invoices copied the service period verbatim from the template invoice, so every recurring invoice claimed the same period | Service period derived from the periodic's schedule |
| `locale.setlocale()` per request for currency/date formatting - process-global and not thread safe (gen1 knew: see braindump.txt) | Babel, which formats against explicit locale objects |
| "Business essentials" (number generator, VAT scheme, currency, business-year start) only frozen client-side once the year was active | Enforced server-side (422 on attempts to change them) |
| Transaction abort by hand (`req.tm.abort()`) scattered through views, sometimes forgotten | `tm.commit_veto = pyramid_tm.default_commit_veto`: any 4xx/5xx response aborts the transaction |

### Maintainability

- **Python 2 to Python 3.11+.** gen1 used `except X, e`, `dict.has_key`,
  `unicode()` and other constructs that no longer parse.
- **Packaging**: `setup.py` replaced by `pyproject.toml`; `src/` layout.
- **SQLAlchemy 2.0**: typed `Mapped[...]` declarative models; the global
  `scoped_session` with `ZopeTransactionExtension` (an API removed from
  zope.sqlalchemy years ago) replaced by request-scoped sessions via
  `zope.sqlalchemy.register()` and `pyramid_tm`, following the current
  pyramid-cookiecutter-starter pattern.
- **Migrations**: Alembic (`ims:migrations`), instead of a
  create-all-and-hope script. `ims-initialize-db` runs `upgrade head` and
  creates the first user. Convention while unreleased: there are no
  installations in the field, so schema changes are folded into the
  single initial revision (regenerate via `alembic revision
  --autogenerate` against an empty database). From the first release on,
  every schema change gets its own revision.
- **marshmallow 4**: gen1 used a pre-1.0 API (`dump().data`, error tuples).
  Two marshmallow-4 pitfalls found by tests are worth recording: validators
  must raise `ValidationError` (merely returning `False` no longer fails
  validation), and schemas no longer build ORM objects here - views copy an
  explicit allow-list of fields onto entities instead of `DBSession.merge()`
  on client-supplied objects.
- **One template engine.** gen1 shipped four (Chameleon, Mako, Jinja2,
  Cheetah). gen2 uses Jinja2 everywhere: web pages, the plain-text invoice
  template, and the LaTeX invoice template (with `\VAR{}`/`\BLOCK{}`
  delimiters so template syntax cannot collide with LaTeX). Dict keys named
  like dict methods (`invoice.items`) are a known Jinja2 trap; the render
  context therefore uses `line_items`.
- **Plugins**: the metaclass "mount point" plus `from plugins import *`
  replaced by explicit registries (`NUMBER_GENERATORS`,
  `INVOICE_TEMPLATES`). Same extension points, no import-order magic. The
  abandoned `tex` package (and Cheetah) replaced by a `subprocess` call to
  `latexmk`/`pdflatex` in a scratch directory.
- **Tests**: gen1 had none (an empty scaffold file). gen2 has a
  pytest/WebTest suite covering login, CSRF, per-user isolation, the full
  invoice lifecycle (preview, issue, numbering, multi-rate VAT, cancel,
  delete-only-last), settings freezing, plugin scoping and LaTeX source
  generation.

### Ownership enforcement

gen1 left "ensure when getting all results, only results for the currently
logged in user are returned" as an open item in braindump.txt. gen2 enforces
it with one deliberate pattern rather than framework machinery: **every**
query in the API views filters on `request.identity.id` (the authenticated
user), foreign or unknown resources uniformly return 404, and `user_id` is
`dump_only` in every schema so a request body can never reassign ownership.
The alternative - Pyramid route factories that load the resource and attach
a per-object access-control list - would let the framework do the 404/403
distinction, but for four resource types the explicit filter is easier to
audit; the isolation tests (clients, invoices, periodics, summaries) pin the
behaviour either way.

### Plugin scoping

Invoice templates and number generators are available to everybody by
default; setting a `users` attribute on the plugin restricts it to the
listed user ids and/or usernames (one entry for a single user, several for a
group):

    class HouseTemplate:
        id = "ab12cd34"
        users = ["alice", 7]

Enforcement happens at three layers: `GET /api/refdata` only lists plugins
available to the requesting user; the invoice and settings endpoints reject
an unavailable plugin id as *unknown* (422 - existence is not leaked); and
the issuing pipeline itself re-checks availability, so stored references
(a periodic's template, a user's configured generator) that get restricted
later fail with a clean 412 instead of silently rendering.

### Numbering and transactional integrity

Invoice numbers must be duplicate-free and gap-free - gen1's central worry
(allocate a number, fail to produce the invoice, and the numbering scheme
has a hole). gen2 guarantees both with a counter table plus the request
transaction:

- `invoice_sequences` holds one row per user and business year. Issuing an
  invoice claims the next position with an `UPDATE ... SET last_seq =
  last_seq + 1` **inside the same transaction** as the invoice `INSERT`.
  - *No gaps*: if anything after the claim fails (template error, crash,
    4xx/5xx via `commit_veto`), the rollback reverts counter and invoice
    together; the next attempt receives the same number.
  - *No duplicates*: the `UPDATE` takes the write lock (row lock on
    PostgreSQL, database write lock on SQLite, `busy_timeout` set), so
    concurrent issuers serialize *before* any number is computed. This
    also closes the subtle case the count-based scheme (gen1 and early
    gen2) could not: a generator whose output varies per client would let
    two racing requests consume the same sequence position with
    textually different numbers.
  - Counter rows are created lazily on the first claim of a business year
    and are never deleted. The first claim is provably position 1: every
    issued invoice claims a row, `date_issued` is bounded to the claim
    window, and the anchor is immutable once invoices exist - so a window
    without a row cannot contain invoices.
- Number generators derive their **year prefix from the business year**
  (`invoice.businessyear_start` in the plugin context), not from today's
  calendar year as in gen1. Sequences count per business year, so a
  calendar prefix collides annually for any business year not starting
  Jan 1: the Apr-Mar year 2025/26 issues 26-00001 in January, the next
  window restarts positions and issues 26-00001 again in May - gen1 would
  have stored the duplicate; under the unique index it would have been an
  unresolvable 409 loop.
- Previews read the counter without claiming (`peek`), so they never
  consume a number - and still show the number the invoice would get.
- Deleting an invoice is only allowed for the most recent one (as in
  gen1) *and only within the current business year* (stricter than gen1:
  a freed position in a closed year could never be reused, leaving a
  permanent gap there). The deletion returns the position to the counter,
  so the number is reused by the next invoice.
- The partial unique index on issued `(user_id, number)` remains as a
  second line of defence; violations surface as 409, never as a stored
  duplicate.
- Cancellations: `cancels_id` is unique, so an invoice can be cancelled
  exactly once even when two cancel requests race past the
  application-level check; the loser gets 409.
- Periodics: the next run is claimed with a conditional
  `UPDATE ... WHERE times_issued = <expected>` (optimistic locking). Two
  racing "issue" clicks can no longer bill the same period twice; the
  loser gets 409.

tests/test_numbering.py pins each of these, including a two-thread race
that asserts distinct, consecutive numbers.

### VAT treatments

**Authoritative specification: [VAT.md](VAT.md)** - law, model,
enforcement, rendering contract and extension checklist; keep it updated
with any VAT-related change. Summary:

Whether and why VAT appears on an invoice is an explicit enum
(`invoice.vat_treatment`), not something derived from missing rates: the
*reason* decides which statement the invoice must legally carry
(§ 14 Abs. 4 UStG - see <https://www.gesetze-im-internet.de/ustg_1980/__14.html>).
Supported to start: `standard`, `small_business` (§ 19 UStG),
`exempt` (e.g. § 4 UStG), `reverse_charge` (§ 13b UStG / Art. 196 VAT
Directive). One treatment per invoice; genuinely mixed supplies belong on
separate invoices.

Where the legal wording lives: the notices are neither template-specific
nor templating-engine-specific - they are language-specific legal text.
All document strings (VAT notices, tax-identifier labels, the due-date
line) live in per-language JSON catalogs under `data/l10n/<language>.json`
- not in Python code, and with no `if language == "de"` branches anywhere.
Entries are `str.format()` patterns so word order belongs to the
translation; lookup falls back full locale -> language -> English, so
adding a language means adding a file. At render time the strings are
selected by the user's invoice locale, escaped by the active renderer,
and handed to templates as ready strings (`invoice.vat_notice`,
`invoice.tax_ids`, `invoice.payment_terms`). A template's obligation
shrinks to printing them - which its `features` declare and the pipeline
verifies.

Enforcement (fail before a number is claimed, never render incompletely):

- Issuer consistency: `small_business` requires a profile without a VAT
  scheme; `standard`/`exempt` require one; rates must be present under
  `standard` (every item) and absent otherwise.
- Recipient requirements: `reverse_charge` refuses to issue unless both
  the issuer's and the client's VAT ID exist; both are printed.
- Identification: every invoice needs the issuer's tax number or VAT ID
  (§ 14 Abs. 4 Nr. 2) - part of `set_up`, printed via `tax_ids`. New
  fields: `users.tax_number`, `users.vat_id`, `clients.vat_id` (optional
  on the client until a treatment needs it). Verified against the
  statutes (2026-07): the requirement holds for regular invoices
  (§ 14 Abs. 4 Nr. 2 UStG), for simplified small-business invoices
  (§ 34a UStDV, since 2025: Steuernummer, USt-IdNr or the new
  Kleinunternehmer-IdNr), and reverse charge/intra-community supplies
  demand specifically the USt-IdNr of both parties (§ 14a Abs. 1, 3, 7).
  The only exceptions are small-amount invoices up to 250 EUR
  (§ 33 UStDV) and tickets (§ 34 UStDV), which this tool does not
  produce - it always issues full invoices, and stating more than
  required is always permitted.
- Exactly one issuer identifier appears per invoice ("oder" in both
  statutes). Three identifier fields exist - `tax_number` (the
  Finanzamt-issued Steuernummer, NOT the personal 11-digit Steuer-ID,
  which § 139b AO reserves for natural persons and which is not a valid
  invoice identifier), `vat_id` (USt-IdNr) and `ku_id`
  (Kleinunternehmer-IdNr, EU small business scheme, since 2025) - and
  `issuing.resolve_issuer_tax_ids()` picks one: reverse charge pins the
  USt-IdNr of both parties (§ 14a leaves no choice); otherwise vat_id,
  then ku_id (lawful only under § 34a, i.e. the small-business
  treatment), then tax_number. A configuration whose only identifier is
  invalid for the invoice's treatment fails with 422.
- Templates receive the identifiers structured, not pre-formatted:
  `invoice.tax_ids` is a list of `{kind, label, value}` entries (label
  localized from the l10n catalogs, value escaped by the renderer), so
  each template controls formatting and placement.
- Template capabilities are load-bearing, not decorative: an invoice whose
  treatment is not in the template's `vat_treatments`, whose items the
  template cannot render, or whose multiple rates need a breakdown
  (§ 14 Abs. 4 Nr. 7) the template does not support, is rejected with 422
  naming the field. gen1 declared `features` but never checked them.

The frontend mirrors the rules (treatment select filtered by issuer type,
template select filtered by treatment, VAT inputs hidden for no-VAT
treatments, client-VAT-ID warning) - but the server-side checks in
`services/issuing.py` are the enforcement.

### Payment terms (Zahlungsziel)

`users.default_payment_days` (default 14) is the profile-level payment
term; each invoice stores its resolved `date_due` - an explicit override,
or `date_issued + default` computed at issue time. The PRINTED wording
is prose: `invoices.payment_terms` (a text-preset/prose-default field
carrying `::date_due::`), substituted at issue like the other prose
fields. An invoice WITH a due date always states it - the pipeline
falls back to the l10n baseline wording when the field was never set
(None: API callers, periodics); an EMPTY STRING means deliberately
none (the form's deselect checkbox) and suppresses the fallback.
WITHOUT a due date the no-due variant
(`prose_default.payment_terms_no_due`) applies instead, and the form's
prefill follows the due-date checkbox. Cancellations never carry a
payment line - they do not request payment. A concrete date is
stored rather than the delta so that unpaid-and-due invoices can be
filtered with a plain `date_cleared IS NULL AND date_due < today` (a
dunning view can build on this later). The due date must not precede the
date of invoice (422), is printed on the rendered documents ("Zahlbar
bis:" / "Payment due by:", localized like the VAT notices), and is NULL
on cancellations - there is nothing to pay. The invoice list already
badges unpaid invoices past their due date as overdue.

An invoice may also deliberately state no due date at all: the creation
payload carries a load-only tri-state `with_due_date` (true = explicit or
computed date, false = none - supplying a date alongside is a 422
contradiction, absent = the profile default `default_due_notice`
decides). `date_due = NULL` is the single representation of "no due
date"; templates check it (via the resolved `invoice.payment_terms`,
`{label, date}`) and omit the
notice, and such invoices can never become overdue.

### Item quantities

Items may carry an optional `quantity` (decimal, three places - hours
like 2.5 are first-class). All-or-nothing per invoice, schema-enforced:
a mix of with- and without-quantity items has no sound interpretation of
the amount column. With a quantity, `invoice_items.amount` is the price
PER UNIT; the net line total derives as `quantity x amount`, quantized
per line (so the printed numbers recompute exactly), and VAT/gross build
on the line total. Without, the amount IS the line - unchanged gen2
behaviour, `quantity IS NULL`. The invoice's frozen net `amount` is the
sum of line totals. Cancellations negate the unit price and keep the
quantity (HALF_EVEN rounding is symmetric, line totals negate exactly).
Templates receive `line_items[].quantity` locale-formatted (or None) and
print it as a `23x` prefix; `invoice.with_quantities` is the derived
invoice-level flag (like `no_vat`: computed, never stored) for
template-wide decisions; `line_items[].amount` stays the line total,
the unit price is not part of the render contract. The form gates the
whole feature behind a "Quantities" checkbox (all-or-nothing made
visible); entered amounts then mean unit prices.

### Item presets and item-table headers

An item preset (name, language, item rows, net/gross flag, column
captions, quantities default) prefills one OR MORE item rows - the same
philosophy as text presets: consumed at selection, never referenced by
the invoice afterwards. In the invoice form's picker every ROW is a
singular entry (grouped under the preset's name); one pick inserts one
item - the rows bundle exists for authoring, not for bulk insertion. Rows carry {desc, amount, vat_perc} as JSON
(amounts as strings - JSON holds no Decimal; validated as decimals in
the schema); desc is required per row, amount and rate are prefills.
The amounts' meaning is ONE net/gross flag per preset (mirroring the
form's single entry mode), converted on insertion using each row's VAT
rate; the rates prefill the existing dropdown, adjustable as usual. The
editor keeps a blank trailing row ready (grow-as-you-type, UI-only -
blank rows never save).

The captions ({quantity, desc, amount} - the columns are fixed, captions
relabel them) are the item "type", identified by CONTENT: whitespace is
trimmed on save so invisible differences cannot split a type. They live
as an invoice-level field (`invoices.item_headers`, editable directly in
the form's table head, proposed by the first typed preset), because
items are same-type per invoice today; deliberately NOT enforced in the
schema - a `mixed_item_types` template capability can lift it later, at
which point the field moves per-group. Frozen at issue like `amount`:
catalog edits must never change issued documents. The preset dropdown
offers only presets whose captions match the invoice's (untyped matches
anything). Templates print the captions as the item table's header row
when set; no captions, no header row.

Cancellations print NO item lines and no header row: the mandatory
reference to the original imports the item detail (§ 31 Abs. 5 UStDV -
only the corrected data need appear), and suppressing the lines removes
every render-time dependency on catalog state. The items are still
COPIED onto the cancellation record (amount derivation, per-rate VAT),
and the per-rate negated VAT breakdown plus totals stay printed - a
mixed-rate cancellation must state each VAT correction (§ 17 UStG on
the recipient side). Conformance pins both directions per template.

### Business-year arithmetic

Business years may start on any day (`date_businessyear_start` is the
anchor), so every boundary is an anniversary computation - and anniversary
arithmetic is where date libraries surprise:

- dateutil's `relativedelta` clamps `Feb 29 + 1 year` to Feb 28
  (documented behaviour). A window computed as `clamped_start + 1 year`
  then ends one day *before* the anniversary in the year the leap day
  returns - empirically: with anchor 2024-02-29, `businessyear_start_for`
  and the counter window disagreed about 2028-02-28. All boundaries are
  therefore derived from the anchor via explicit anniversaries
  (`anchor.replace(year=...)`), never by adding years to a derived start.
- Feb 29 anchors are rejected at input: the day does not exist in three
  out of four years, and every convention for the missing day is
  arbitrary. Pick Feb 28 or Mar 1. Should one reach the database anyway,
  the arithmetic raises instead of silently picking a convention.
- The anchor is **immutable once any invoice exists** (even a fully
  cancelled one - its number lives on): changing it re-partitions the
  windows, and two windows starting in the same calendar year would
  restart sequence positions under the same number prefix. A real
  business-year change is a fiscal event; model it as a new account.
- A property test walks five years day by day over six anchors asserting
  that every day belongs to exactly one business year and that windows
  are contiguous.
- `date_issued` must fall inside the current business year, enforced
  server-side: the lower bound is a gen1 decision (no issuing into the
  previous business year), the upper bound keeps claim and release keyed
  to the same counter window (delete gives the position back to the
  window of `date_issued`). The lower bound also caps at the anchor, so
  an anchor set in the future does not open a phantom previous year.
- The settings freeze (`businessyear_active`) is scoped to effective
  invoices - neither cancellations nor cancelled - *of the current
  business year*. gen1 combined an all-time check with the date of the
  last invoice of any kind, which froze a new year's settings when it
  contained nothing but the cancellation of an old invoice. Fully
  cancelling everything issued in the year reopens the settings (gen1's
  intended repair flow); numbering does not depend on this flag.
- Frontend date handling: date-only values are parsed as local dates for
  display (`new Date("YYYY-MM-DD")` is UTC midnight and shows the
  previous day west of Greenwich), and the business-year-end preview uses
  UTC accessors throughout. The "new business year" notice compares
  against the server-computed `date_current_businessyear_start` instead
  of gen1's calendar-year comparison.
- Periodics use month arithmetic (`date_first + n * interval` months,
  always from the anchor date) - month-end clamping applies per period
  and windows stay contiguous without drift; this matches gen1's
  documented intent and is left as is.
- Boundaries are calendar dates against naive-UTC timestamps; user-entered
  invoice dates are midnight exact, so no timezone shift applies. Only
  server-generated timestamps (cancellations, periodic runs) near local
  midnight can land on the neighbouring UTC day - accepted for a
  self-hosted single-timezone tool.

## Locale identifiers: one vocabulary, one conversion point

gen1 lived in two locale worlds - POSIX identifiers (`de_DE.UTF-8`, from
`locale.locale_alias`, for `setlocale`) on the backend and BCP 47 tags
(`de-DE`, for Intl) in the browser - bridged by guesswork fallbacks
(`xx_yy` -> `xx-yy` -> `xx`). gen2 removes the problem structurally:

- Canonical storage format for both `locale_invoices` and
  `locale_interface` is the **Babel identifier** (underscore form,
  `de_DE`), validated at input via `Locale.parse`; the offered list comes
  from Babel's registry, so POSIX aliases and `.UTF-8` codesets can never
  enter the database.
- Backend consumers (Babel formatting, l10n catalogs) use that format
  natively; the catalog fallback chain normalizes separators defensively.
- The browser's Intl API is the only consumer needing BCP 47, served by
  exactly one conversion: `uiLocale()` in app.js (`_` -> `-`; Babel
  identifiers map onto valid BCP 47 under that swap).
- Two gen1 consumers vanished entirely: the datepicker (native date
  inputs localize themselves) and `setlocale` (replaced by Babel).

## Document localization: string ownership layers

Three layers, deliberately distinct - do not merge them:

1. **Core l10n catalogs** (`data/l10n/*.json`, per invoice locale):
   legal notices (`vat_notice.*`), identifier labels (`tax_id_label.*`),
   the due-date label, and generic document labels (`doc_label.*` -
   invoice/cancellation/date/total/service period/VAT line) that
   language-neutral templates draw from the context
   (`invoice.labels`, `group.vat_label`, `invoice.vat_label`).
2. **Prose prefill chain** (weakest to strongest): the l10n catalogs
   ship a baseline for the five prose fields (`prose_default.*`,
   placeholder-bearing). Data structures gender salutation/body/
   valediction as [organisation, Mr., Mrs.] variant lists; consumers
   fall back to variant [0] when [1]/[2] are unset, so a single-element
   list acts as a generic text. The preset editor currently offers
   variants only for the salutation (decision 2026-07); the capability
   stays in schema and prefill logic. **Text presets** - named,
   language-specific, user-owned sets managed on their own page - beat
   that baseline. The invoice form offers only presets whose language
   matches the invoice locale; the user settings hold a *reference* to
   a default preset (`defaults.text_preset_id`), no prose. Presets are
   pure form-fill helpers: never stored on the invoice (see
   "Placeholders" below), and empty preset fields fall through to the
   baseline. DECISION REVERSED (2026-07): template plugins previously
   shipped these defaults (`features["defaults"]`) so third-party
   templates could bring their own texts; that coupled wording to the
   rendering plugin. Prose defaults are template-independent now;
   third-party templates may suggest a preset in their README.
3. **Template-fixed wording** (hardcoded strings in the template source,
   e.g. g-brief's "Gesamtbetrag", "zzgl. ... Umsatzsteuer", subject
   line): part of the template's identity. A template containing such
   strings MUST declare `features["languages"]` (g-brief: `["de", "en"]`,
   bounded by the g-brief class's own text sets);
   the pipeline rejects invoices in other locales with 422 - a
   mixed-language document must never render. Templates without the key
   must use only context-provided localized strings and thereby serve
   any locale (English catalog fallback applies).

### Placeholders: substituted at issue time, prose frozen after

Placeholders in the prose fields (`::client_name::`, `::user_name-full::`,
...) are replaced when the invoice is ISSUED, and the substituted text is
what gets stored - the invoice records what was actually written to the
recipient (gen1 did the same, deliberately). Consequences, all intended:

- **Issued prose is frozen.** The stored salutation/body/footer/
  valediction/signature are literals; nothing about them changes when
  master data changes later. The rendered document (`final`) is immutable
  anyway.
- **Placeholders are not carried over.** "Edit as new" and cancellation
  copy the stored prose verbatim; the placeholder markers were consumed
  at issue time and no raw pre-substitution form is kept. If the client
  was renamed X -> Y in the meantime, copied prose still reads "X" - the
  form shows exactly what will be printed, so the mismatch is visible
  before issuing, but spotting it is on the user.
- **References re-resolve, literals do not.** On the new document the
  following ARE current: the invoice number (always freshly claimed),
  the client's name/address in the recipient block (resolved from the
  live record via `client_id`), the template (current plugin), the
  issuer's data from the user profile, and any placeholders typed into
  the new form. Only prose copied from the source invoice stays as it
  was.

### Drafts: raw stencils, consumed on issue

Drafts store the form content RAW - placeholders unsubstituted, no
number, no due-date resolution, no rendering; validation is relaxed to
the point that an empty draft is legal (a client is only required to
ISSUE). A draft therefore acts as a stencil: issuing re-resolves
placeholders and references against current data at that moment.

**Consume-on-issue is a deliberate decision (2026-07)**: issuing
converts the draft row itself into the final invoice; the draft does
not survive as a copy. Chosen over keep-on-issue so no pile of stale
drafts accumulates whose text silently diverges from what was issued.
The known cost: a draft is a stencil only UNTIL it is issued - and
because prose freezes at issue time, "Edit as new" on the issued
invoice reproduces the frozen text, not the placeholder form. For
recurring needs use the tools meant for them: text presets for
recurring prose, periodic invoices for recurring complete invoices,
or simply keep a draft unissued as a master and duplicate its content
manually before issuing. Revisit trigger: if "duplicate draft" gets
requested, add it as a button rather than changing the issue
semantics.

### Built-in template inventory

- `latex_gbrief` - PDF, the gen1-era German letter (local SEPA-extended
  fork of g-brief 4.0.2); languages de/en. **LEGACY** (2026-07-08):
  superseded by latex_gbrief2, hidden for new invoices (`deprecated`
  flag), kept registered so existing invoices resolve their template.
- `latex_gbrief2` - PDF, customized g-brief2 class with letterhead
  columns (sender/contact/bank); languages de/en. **THE REFERENCE
  TEMPLATE** (2026-07-08): must always support the full current feature
  set; new invoice-facing functionality is not done until this template
  renders it. Enforced by tests/test_template_conformance.py, which
  also checks every template's declared features against its actual
  rendering.
- `latex_scrlttr2` - PDF, KOMA-Script scrlttr2 (DIN 5008): configures
  the maintained class instead of forking it; bank details in the
  first-page footer, contact fields as komavars; languages bounded only
  by the shared babel mapping.
- `simple_text` - plain text, language-neutral (catalog labels only).

All declare the four VAT treatments and the multi-rate breakdown; the
registry (`plugins.INVOICE_TEMPLATES`) is the runtime truth.

## UI language: deliberately English-only

The web interface is not internationalized: all UI text (labels, hints,
dialogs - including the cross-border VAT advisory) is English, hardcoded
in the page templates and app.js. This is a deliberate whole-or-nothing
decision: localizing individual islands would produce a mixed-language
interface, which is worse than a consistent English one. gen1 carried
"translation / internationalization of UI" as an open TODO and never
implemented it either; `users.locale_interface` affects only number and
date formatting (via Intl), and the `langs_interface` reference data is a
placeholder.

**Not to be confused with document localization, which IS implemented**:
everything printed on invoices (VAT notices, tax-identifier labels, the
due-date line) is localized through the l10n catalogs
(`data/l10n/<language>.json`), selected by the user's *invoice* locale -
legal wording on documents cannot be English-only.

If UI translation is ever tackled, do it wholesale: the l10n mechanism
extends naturally (a `ui.*` key namespace resolved by `locale_interface`
with English fallback, exposed to page templates via a per-request
helper), but the far larger surface is the strings inside `app.js` and
the page templates - budget for all of them at once.

## Frontend: replaced

gen1's frontend was a single-page application built on Backbone 1.3 with
five extension libraries (stickit for two-way binding, deepmodel, paginator,
relational), jQuery, Underscore templates, Bootstrap **4 alpha 5**,
bootstrap-datepicker, Font Awesome, pdf.js, and three charting libraries of
which one was used. Backbone and its plugin ecosystem have been effectively
unmaintained for years; Bootstrap 4 alpha was a pre-release even in 2016.

gen2 is a multi-page application: Pyramid/Jinja2 renders one shell per page,
and one [Alpine.js](https://alpinejs.dev/) component per page talks to the
JSON API with `fetch()`. Alpine (~46 KB minified) covers exactly what
Backbone+stickit was used for - declarative two-way binding and small
reactive view models - without a build step, which keeps the "no Node.js
toolchain" property of gen1 while dropping seven libraries.

| gen1 | gen2 | Why |
|---|---|---|
| Backbone + stickit + deepmodel + paginator + relational + jQuery + Underscore | Alpine.js 3.15 | minimal, actively maintained, no build step |
| Bootstrap 4 alpha 5 + Font Awesome | Bootstrap 5.3 (CSS + bundle only) | current stable; no jQuery dependency; icons dropped |
| Chart.js 2.1 (+ unused canvasjs, chartist) | Chart.js 4.5 | one maintained chart library |
| pdf.js canvas rendering for previews, `data:` URI iframes for documents | Blob URLs in an `<iframe>`; the browser's native PDF viewer | removes a ~2 MB dependency |
| bootstrap-datepicker | `<input type="date">` | native, localised by the browser |
| Client-side revenue/summary aggregation over all invoices | `GET /api/stats/monthly` and `GET /api/clients/{id}/summary` (SQL `SUM`) | the database is the right place to add numbers |

Vendoring policy: the three libraries are committed under
`ims/static/vendor/` with the version in the file name. They were downloaded
as npm registry tarballs and verified against the registry's SHA-512
`dist.integrity` value - no CDN at runtime, no npm toolchain, no exposure to
npm post-install scripts. Given the state of npm supply-chain attacks in
2025/26 (Shai-Hulud worm, axios and @redhat-cloud-services compromises; see
<https://unit42.paloaltonetworks.com/monitoring-npm-supply-chain-attacks/>),
pinned-and-verified vendoring is the conservative choice for three files.
None of the chosen libraries appear in the documented compromise campaigns.

## API surface (was `/json/*`, now `/api/*`)

- `GET/PUT /api/user` - current user profile/settings
- `GET /api/refdata` - countries, currencies, VAT schemes, locales, number
  generators, invoice templates (gen1 spread this over seven endpoints)
- `GET/POST /api/clients`, `GET/PUT/DELETE /api/clients/{id}`,
  `GET /api/clients/{id}/summary`
- `GET /api/invoices?year=` (envelope with `has_prev`/`has_next` - the
  "page" is a business rule here: one page per calendar year, as in gen1),
  `POST /api/invoices`, `POST /api/invoices/preview`,
  `GET/PATCH/DELETE /api/invoices/{id}`, `POST /api/invoices/{id}/cancel`
- `GET /api/periodics`, `POST /api/periodics/{id}/issue`
- `GET /api/stats/monthly?year=`

Error contract (kept from gen1, made consistent): `422` with
`{"errors": {field: [messages]}}` for validation, `412` with
`{"exception": ...}` for template/renderer failures, `409` for conflicts
(cancel twice, delete non-last invoice, delete client with invoices, number
collision).

## Deliberate behaviour changes

- A cancellation invoice is issued **at cancellation time**; gen1 copied the
  original issue date, which distorts the numbering sequence across business
  years.
- Minimum password length is 8 (was 6); postal-code and house-number
  validation no longer assumes German formats.
- The invoice number is unique per user; a rare concurrent collision returns
  409 instead of persisting a duplicate.
- Dropped because they were dead in gen1: the users-list/admin stubs, the
  inert e-mail settings section, the unused interface-translation endpoint.
  Periodic invoices can be viewed and issued, as in gen1; creating them
  still has no user interface (they can be inserted via the database).

## Known limitations

- SQLite implies a single writer; fine for the intended single-household /
  freelancer use. The SQLAlchemy layer is dialect-agnostic (the partial
  index carries a `sqlite_where`; add a `postgresql_where` when moving).
- PDF output needs a LaTeX toolchain (`latexmk` or `pdflatex`) plus the
  `g-brief` class and the `draftwatermark` package at runtime; without it,
  the plain-text template still works and PDF requests fail with a clean 412.
- Login throttling and rate limiting are left to the reverse proxy.
- If a Content-Security-Policy header is added later, Alpine's standard
  build needs `unsafe-eval`; swap in `@alpinejs/csp` in that case.

## Dependency baseline (2026-07-04, `pip-audit`: no known vulnerabilities)

| Package | Version | Released |
|---|---|---|
| pyramid | 2.1 | 2026-03-11 |
| SQLAlchemy | 2.0.51 | - |
| alembic | 1.18.5 | - |
| marshmallow | 4.3.0 | - |
| waitress | 3.0.2 | - |
| zope.sqlalchemy | 4.1 | - |
| pyramid-tm | 2.6 | - |
| pyramid-jinja2 | 2.10.1 | - |
| argon2-cffi | 25.1.0 | - |
| babel | 2.18.0 | - |
| bootstrap | 5.3.8 | 2025-08-26 |
| alpinejs | 3.15.12 | 2026-04-30 |
| chart.js | 4.5.1 | 2025-10-13 |
