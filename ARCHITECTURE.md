# IMS - architecture

Current-state design reference: how the system is built and which
invariants hold. Companion files: TEMPLATES.md (document rendering and
plugin contract), VAT.md (legal single point of truth), DEVELOPMENT.md
(process, pitfalls, roadmap), DECISIONS.md (dated decision log).

## Ownership enforcement

Every query in the API views filters on `request.identity.id`; foreign
or unknown resources uniformly return 404, and `user_id` is `dump_only`
in every schema so a request body can never reassign ownership. This is
one deliberate pattern instead of framework machinery (route factories +
per-object ACLs) - for four resource types the explicit filter is easier
to audit; the isolation tests pin the behaviour.

## Plugin scoping

Invoice templates and number generators can be restricted to named
users. The mechanism, its three enforcement layers and the authoring
guide are in TEMPLATES.md ("Registries").

## Numbering and transactional integrity

Invoice numbers must be duplicate-free and gap-free. Guarantees come
from a counter table plus the request transaction (`pyramid_tm`,
explicit manager, `commit_veto` aborting on any 4xx/5xx):

- `invoice_sequences` holds one row per user and business year. Issuing
  claims the next position with `UPDATE ... SET last_seq = last_seq + 1`
  **inside the same transaction** as the invoice `INSERT`.
  - *No gaps*: if anything after the claim fails (template error, crash,
    4xx/5xx), the rollback reverts counter and invoice together; the
    next attempt receives the same number.
  - *No duplicates*: the `UPDATE` takes the write lock (row lock on
    PostgreSQL, database write lock on SQLite with `busy_timeout`), so
    concurrent issuers serialize *before* any number is computed - even
    for generators whose output varies per client.
  - Counter rows are created lazily on the first claim of a business
    year and never deleted; the first claim is provably position 1
    because `date_issued` is bounded to the claim window and the anchor
    is immutable once invoices exist.
- The claimed position is persisted on the invoice (`seq_position`).
  **Deletion keys on it**: only the invoice holding the HIGHEST claimed
  position of the current business year may be deleted, and deletion
  decrements the counter so the number is reused. Dates are the wrong
  axis for this - `date_issued` is caller-chosen within the year and
  `date_created` predates issue for consumed drafts.
- Deleting is further restricted to the current business year (a freed
  position in a closed year could never be reclaimed) and warns loudly
  in the UI (GoBD/§ 14b: for anything that ever reached a recipient, a
  Stornorechnung is the correct instrument - the law behind this is in
  VAT.md § 7c).
- EDITING the last invoice follows the same eligibility and warnings:
  an atomic release-and-reissue on the same row (position handed back
  and immediately reclaimed inside one transaction - the number stays,
  a failure leaves the original untouched). Cancellations are excluded
  (their content derives from the original). Payment state and notice
  history survive; an explicit reminder mute does too.
- `date_created` is stamped at issue: the issued invoice is a new
  document; a consumed draft's creation time is the draft's biography.
- Previews `peek` the counter without claiming - they never consume a
  number and still show the number the invoice would get.
- Second lines of defence at the storage layer: partial unique index on
  issued `(user_id, number)`; unique `cancels_id` (an invoice can be
  cancelled exactly once even under a race); optimistic locking on
  periodic runs (`UPDATE ... WHERE times_issued = expected` - two racing
  "issue" clicks cannot bill the same period twice); CHECK constraints
  keeping drafts sterile (a draft row can never carry a number, a
  rendered final, or a cleared date). Number generators derive year
  prefixes from `invoice.businessyear_start`, never the calendar year.

Why a counter table at all: its CONTENT is redundant (`last_seq` ≈
`MAX(seq_position)` of the year) - its ROW is the point, and a lock
cannot be derived. Any derive-on-the-fly scheme (`COUNT`/`MAX` + 1) is
an unguarded read-then-write: two concurrent issuers both read 4, both
claim position 5, and with client-prefixed numbers (a lawful global
scheme the generator contract deliberately allows) the strings differ,
so the `(user_id, number)` unique index waves the duplicate through -
the year's positions end up 5, 5, 7: a silent gap, discovered at audit.
Declarative alternatives fall short: `UNIQUE (user_id, seq_position)`
is wrong across years (positions restart; the business year is not a
column), and a never-restarting unique position closes issue-vs-issue
optimistically but not delete-vs-issue (different values never collide;
the released position is skipped - gap again). Table locks and
SERIALIZABLE-plus-retry also work, but dialect-specifically or with
request-replay machinery; the one-row `UPDATE` is the smallest
primitive that behaves identically on SQLite and PostgreSQL.
`seq_position` is the other half: a snapshot of the claimed fact,
otherwise recoverable only by inverting a number-generator plugin of
the right version (generators expose `seq_of` for exactly this
inversion) - same family as the party snapshots. The table is
the cost of keeping two freedoms at once; giving up either opens a
documented way out (position-injective generators -> the number index
suffices; no deletion -> a never-restarting `UNIQUE seq_position`
guards the position itself, generators stay free). Both exits are
recorded in DECISIONS.md (2026-07-11).

`tests/test_numbering.py` pins each of these, including a two-thread
race asserting distinct, consecutive numbers and the out-of-date-order
deletion case.

## VAT treatments (cross-cutting view)

**Authoritative specification: [VAT.md](VAT.md)** - law, model,
enforcement and the legally mandated print obligations live there and
only there. The architecture-level points:

- Whether and why VAT appears is an explicit enum
  (`invoice.vat_treatment`), never derived from missing rates; one
  treatment per invoice.
- Every VAT check runs in the issuing pipeline BEFORE a number is
  claimed: a rejected invoice consumes nothing, and a template that
  cannot render a document correctly (declared `features`, see
  TEMPLATES.md) is refused rather than rendering incompletely.
- Legal wording is language-specific catalog data, not code; templates
  receive resolved, escaped strings and structured identifier slots.

The frontend mirrors the rules (selects filtered by issuer type and
treatment, VAT inputs hidden for no-VAT treatments, client-VAT-ID
warning) - the server-side checks in `services/issuing.py` are the
enforcement.

## Domain semantics

### Invoice lifecycle

Draft (raw stencil: placeholders unsubstituted, no number, relaxed
validation - an empty draft is legal) -> issue (freeze: VAT checks,
due-date resolution, placeholder substitution, number claim, render;
the draft row is consumed in place) -> paid (`date_cleared`) ->
cancellation (derived negated counterpart issued now; refund tracked
via `date_cleared` ordered after the original's payment). The mutable
fields on an issued invoice are exactly the ones that never appear on
the document: `date_cleared` (payment state), `remind_after` (reminder
snooze/mute) and `comment` (the internal note - editable on any issued
invoice, cancellations included, regardless of position or business
year). Issued invoices are otherwise immutable - corrections go
through cancel + reissue. Periodics reference a
protected template draft (not issuable or deletable while referenced)
and derive each run's service period from their schedule.

### Placeholders: substituted at issue, prose frozen after

The stored prose is what was actually written to the recipient. "Edit
as new" and cancellations copy stored prose verbatim (markers were
consumed at issue); references re-resolve (number, client block,
issuer data), literals do not. Consume-on-issue rationale and the
revisit trigger: DECISIONS.md 2026-07-05..07.

### Payment terms (Zahlungsziel)

`users.default_payment_days` is the profile default; each invoice
stores its resolved `date_due` (explicit override or issue date +
default). The printed wording is prose (`invoices.payment_terms`,
carrying `::date_due::`), substituted at issue: `None` = the l10n
baseline applies, empty string = deliberately none (deselect suppresses
the fallback). Without a due date the `payment_terms_no_due` variant
applies; `date_due = NULL` is the single representation of "no due
date" (creation payload: tri-state `with_due_date`). A concrete date is
stored (not the delta) so unpaid-and-due filters stay a plain
comparison; the invoice list badges overdue. Cancellations never carry
a payment line.

### Net/gross entry mode (frontend-only interpretation)

`vatIncl` interprets the numbers typed into amount fields - prices are
agreed gross with consumers but net with businesses. Profile default
`defaults.vat_incl`: 0 = derive from the client's entity, 1 = always
net, 2 = always gross. Mode flips convert typed values so their
economic net value is preserved; switching to a no-VAT treatment keeps
face values. The mode never reaches the backend: payloads carry net,
the model stores net, every document states net, VAT and gross. The
only gross->net conversion in the system is the frontend's division by
`(1 + rate/100)`.

### Item quantities

Optional decimal `quantity` per item (all-or-nothing per invoice,
schema-enforced): the amount becomes the price PER UNIT and the net
line total derives as `quantity x amount`, quantized per line so
printed numbers recompute exactly; VAT/gross build on line totals, the
invoice's frozen `amount` is their sum. Cancellations negate the unit
price and keep the quantity (HALF_EVEN negates symmetrically). Render
contract details: TEMPLATES.md.

### Item presets and item-table headers

An item preset prefills one item row (desc, amount + net/gross meaning,
VAT-rate prefill) and may carry column captions plus a quantities
default - like text presets, consumed at selection, never referenced by
the invoice. The captions CONTENT is the item "type": headers live
invoice-level (`invoices.item_headers`, editable in the form's table
head, proposed by the first typed preset, frozen at issue like
`amount`), the preset picker offers only matching types, and the type
binds only while items exist. Deliberately not a schema constraint - a
future `mixed_item_types` template capability can lift it, moving the
field per-group.

### Payment reminders (Zahlungserinnerung / Mahnung)

`payment_notices` records one letter per row - name (from the chosen
reminder preset; the only escalation notion), template, dates, frozen
PDF. No prose, no amounts, no invoice number: a notice chases exactly
the original's open gross and never touches the VAT or numbering
pipelines. The offer derives from `invoices.remind_after` (due date, or
issue + 30 days without one; NULL = muted; bumped by snooze and by each
notice). The 30 days are not a payment term: without an agreed time,
payment is due immediately (§ 271 Abs. 1 BGB); § 286 Abs. 3 BGB puts
the debtor in default at the latest 30 days after due date and receipt
of the invoice (consumers only if the invoice pointed that out), which
issue + 30 approximates (receipt is not recorded). Waiting that long
before offering a reminder is an IMS courtesy - legally a Mahnung is
possible as soon as payment is due (§ 286 Abs. 1). Badges (unpaid / overdue /
"due since issue" for no-due invoices / paid / cancelled / refund
pending / refunded / N reminders / snoozed) are derived client-side
from dumped fields, never stored; a cancelled invoice shows no
collection state. The offer itself lives as inline dashboard cards
(`GET /api/invoices/reminders-due`), one per overdue invoice, with
create-reminder / mark-paid / snooze / mute actions - and, elaborated,
as an inline composer on the invoice detail page. No popups.

### Outbound e-mail (the only server-side outbound)

`services/email.py` sends an issued invoice to its client over the
user's SMTP; nothing else in IMS opens an outbound connection, and this
one is dormant until a user configures SMTP (host + encryption). The
service works on an explicit `SmtpConfig`, never global state, so the
settings page can test a config the user is still editing (before it is
saved). Encryption dispatches on the MODE (ssltls = implicit-TLS
socket, starttls = upgrade, none = cleartext), never the port. The
password is stored in the clear (SMTP AUTH needs it) but is write-only
over the API. The send dialog's subject/body come from a localized
built-in default or a per-client override (`clients.email_subject/
body`), `::placeholder::`-substituted once at draft time and editable
per send; the default's language is the user's own invoice locale
(standard catalog fallback, no country/language table). Attachments:
the issued document; for an e-invoice the sender picks the hybrid PDF
and/or the bare XRechnung XML (both by default, at least one). The
recipient defaults to the client but can be sent to the user instead,
and every send optionally BCCs the user (`users.smtp_bcc_self`).

### E-invoices (ZUGFeRD hybrid, profile XRECHNUNG)

With `users.einvoice` on, every issued invoice is a hybrid: the template
renders a PDF/A-3, and `services/einvoice.py` builds an XRechnung CII
XML from the STORED invoice and embeds it (`embed_xml`: attachment
`xrechnung.xml`, Factur-X XMP). The bare XML is kept on the invoice
(`invoices.einvoice`) and served by `GET /api/invoices/{id}/einvoice`.
Previews and drafts get neither the PDF/A-3 wrapper nor the XML. The
VAT category mapping and the legal side are specified in VAT.md § 7a
and 7b, what a template must do for it in TEMPLATES.md (`pdfa3`).

The XRechnung CIUS requires more than § 14 UStG. Each requirement is
enforced where its datum lives:

- **Seller** (a phone or mobile number, an IBAN): when `users.einvoice`
  is saved on (`schemas.user.check_einvoice_requirements`) - the toggle
  cannot be enabled, nor those fields cleared while it is on, without
  them; the issue path does not re-check the seller.
- **Client and invoice** (client e-mail, buyer reference, a named line,
  a due date or payment terms, a PDF/A-3-capable template): before the
  number claim (`issuing._check_einvoice_requirements`).

The buyer reference (BT-10) and the buyer's order number (BT-13) are
invoice properties (`invoices.buyer_reference`,
`invoices.order_reference`). The client carries only a DEFAULT buyer
reference: the form prefills it, the invoice may override it, a draft's
NULL takes the client's default at issue time, and `issue()` freezes
the resolved value. Without a client default the form prefills "-",
sent like a typed value; the API refuses an empty buyer reference. The
order number has no client default. Both are XML-only - no template
prints them, prose may quote them through their placeholders - and are
not stored on invoices issued without e-invoicing.

The one-sum line name (`invoices.amount_desc`) is forced on in the
invoice form while e-invoicing is enabled (checkbox disabled, input
required); otherwise it is optional via its checkbox like the prose
fields. It is also the prose placeholder `::amount_desc::` (empty on
itemised invoices); the one-sum body baseline
`prose_default.body_lump_sum`, which the prefill chain picks when the
item table is empty, prints it.

## Business-year arithmetic

Business years start on any day (`date_businessyear_start` anchors
them); every boundary is an anniversary computation:

- All boundaries derive from the anchor via explicit anniversaries
  (`anchor.replace(year=...)`) - never by adding years to a derived
  start (`relativedelta` clamps Feb 29 and windows drift).
- Feb 29 anchors are rejected at input; should one reach the database,
  the arithmetic raises instead of silently picking a convention.
- The anchor is **immutable once any invoice exists** (even fully
  cancelled - its number lives on): re-partitioned windows would restart
  sequence positions under the same prefix. A real business-year change
  is a fiscal event; model it as a new account.
- `date_issued` must fall inside the current business year (lower bound:
  no issuing into the past year; upper bound keeps claim and release on
  the same counter window; the lower bound caps at the anchor so a
  future anchor opens no phantom year).
- The settings freeze (`businessyear_active`) is scoped to effective
  invoices - neither cancellations nor cancelled - of the current year;
  fully cancelling everything issued in the year reopens the settings.
- A property test walks five years day by day over six anchors
  asserting every day belongs to exactly one contiguous window.
- Frontend date handling parses date-only values as local dates (UTC
  parsing shows the previous day west of Greenwich); the rollover
  notice compares against the server-computed
  `date_current_businessyear_start`.
- Periodics use month arithmetic from the anchor date (month-end
  clamping per period, windows contiguous).
- Boundaries are calendar dates against naive-UTC timestamps;
  user-entered dates are midnight exact. Server-generated timestamps
  near local midnight can land on the neighbouring UTC day - accepted
  for a self-hosted single-timezone tool.

## Locale identifiers: one vocabulary, one conversion point

Canonical storage for `locale_invoices` and `locale_interface` is the
Babel identifier (`de_DE`), validated via `Locale.parse` and offered
from Babel's registry - POSIX aliases and codesets cannot enter the
database. Backend consumers use it natively; the browser's Intl API is
the only consumer needing BCP 47, served by exactly one conversion
(`uiLocale()` in app.js, `_` -> `-`).

## UI language: localized wholesale (en, de)

UI strings live in flat catalogs under `data/l10n/ui/{en,de}.json` -
SEPARATE from the document catalogs (product wording vs document
wording; DECISIONS.md 2026-07-13). The
language part of `users.locale_interface` selects the catalog (the
full locale still drives number/date formatting); anonymous pages use
Accept-Language. Delivery: `l10n.ui_catalog(lang)` merges English as
the base with the language overlay (per-key fallback), the page
context exposes it as `ui[...]` for Jinja and `bootstrap.i18n` for
`t(key, vars)` in app.js/Alpine expressions. Adding a language = one
JSON file. CAVEATS: server-generated API error messages and
marshmallow validation messages remain English (an error-code redesign
- revisit trigger); Alpine `x-for` loop variables must never be named
`t` (they would shadow the lookup helper). Tests assert wording-free
via `l10n.ui_string(key, lang)`. Document localization is separate
(see TEMPLATES.md).

## API surface

- `GET/PUT /api/user` - current user profile/settings
- `POST /api/user/smtp-test` - tests the SMTP config the settings form
  is still editing (connection or a test mail to the user), before it
  is saved
- `GET /api/refdata` - countries, currencies, VAT schemes, locales,
  UN/ECE Rec 20 unit codes, number generators, invoice templates,
  placeholder lists
- `GET/POST /api/clients`, `GET/PUT/DELETE /api/clients/{id}`,
  `POST /api/clients/{id}/vat-check` (takes the register response the
  browser fetched and stores the verdict derived from it)
- `GET /api/invoices?year=` (envelope with `has_prev`/`has_next` - the
  "page" is one business year), `POST /api/invoices` (direct issue),
  `POST /api/invoices/preview`, `GET/PUT/PATCH/DELETE
  /api/invoices/{id}` (PUT edits drafts and reissues the last invoice;
  PATCH sets `date_cleared`, `remind_after` and `comment`),
  `POST /api/invoices/{id}/issue`,
  `POST /api/invoices/{id}/cancel`,
  `GET/POST /api/invoices/{id}/email` (GET = the editable draft the send
  dialog pre-fills; POST = send),
  `GET /api/invoices/{id}/einvoice` (the bare XRechnung XML; 404 for an
  invoice that is not an e-invoice)
- `GET /api/invoices/archive?year=` (the year's issued documents as one
  ZIP), `GET /api/invoices/printout?year=` (the year's PDFs merged into
  one, for printing)
- `GET/POST /api/invoices/drafts` - drafts are year-independent stencils
  with their own collection (creation deliberately NOT a flag on the
  invoice POST: different validation, different side effects)
- `GET /api/invoices/reminders-due` (overdue invoices to offer a
  reminder for), `POST /api/invoices/{id}/notices` (create a reminder
  letter), `GET/PUT/DELETE /api/payment-notices/{id}`
- `GET/POST /api/periodics`, `PUT/DELETE /api/periodics/{id}`,
  `POST /api/periodics/{id}/issue`
- `GET/POST /api/text-presets`, `PUT/DELETE /api/text-presets/{id}`;
  same for `/api/item-presets`
- `GET /api/stats/monthly?year=`

Error contract: `422` with `{"errors": {field: [messages]}}` for
validation; every other error is `{"error": "message"}` - `409` for
state conflicts (cancel twice, delete non-last invoice, client with
invoices, numbering races, unconfigured profile, plugin/render
failures), `404` for unknown/foreign resources, `429` for login
throttling. All DELETEs return `204` without a body.

## Known limitations

- SQLite implies a single writer; fine for the intended single-household
  / freelancer use. The SQLAlchemy layer is dialect-agnostic (the
  partial index carries a `sqlite_where`; add a `postgresql_where` when
  moving).
- PDF output needs a render engine at runtime: for the LaTeX templates
  a LaTeX toolchain (`latexmk` or `pdflatex`) with the packages the
  README lists (the customized `g-brief2` class ships vendored), for the
  HTML/CSS templates WeasyPrint (the optional `html` extra plus the
  pango system libraries). Without its engine a template's PDF requests
  fail with a clean 409; the plain-text template needs neither.
- Login throttling is per process; put reverse-proxy rate limiting on
  top for exposed deployments.
- If a Content-Security-Policy header is added later, Alpine's standard
  build needs `unsafe-eval`; swap in `@alpinejs/csp` in that case.
