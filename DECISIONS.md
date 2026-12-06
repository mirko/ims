# Decision log

Dated, append-only record of design decisions and reversals. It exists
because the git history may be squashed before release: anything worth
knowing later must survive here, not only in commit messages. Reference
docs (ARCHITECTURE.md, TEMPLATES.md, VAT.md) describe the CURRENT state
and link here instead of narrating their own past.

Format: date - decision - why (and revisit trigger where one exists).

## 2026-07-04

- **Pyramid stays.** Mature, maintained, migration buys nothing for a
  small self-hosted app (see HISTORY.md for the full review).
- **Ownership via explicit per-query `user_id` filters**, not route
  factories + per-object ACLs: for four resource types the explicit
  filter is easier to audit; isolation tests pin it.
- **Frontend libraries vendored, no npm toolchain**: three files,
  registry-tarball downloads verified against `dist.integrity`
  (npm supply-chain incidents 2025/26).
- **UI is English-only, wholesale**: localizing islands would produce a
  mixed-language interface. Document strings ARE localized (invoice
  locale, l10n catalogs). Revisit as one project, never per-string.
- **Placeholders substitute at issue; stored prose is frozen** (carried
  from gen1 deliberately): the invoice records what was actually written.

## 2026-07-05 .. 07

- **Feb-29 business-year anchors are rejected** at input, and the
  arithmetic raises rather than picking a convention should one reach
  the DB: every convention for the missing day is arbitrary.
- **Business-year boundaries derive from the anchor via explicit
  anniversaries** (`replace(year=...)`), never `relativedelta` (clamps
  Feb 29, windows drift).
- **Drafts are raw stencils, consumed on issue** (the row becomes the
  invoice). Chosen over keep-on-issue so no stale drafts accumulate.
  Revisit trigger: if "duplicate draft" gets requested, add a button -
  do not change issue semantics.
- **Prose defaults are template-independent.** REVERSAL: template
  plugins previously shipped prose defaults (`features["defaults"]`);
  that coupled wording to the rendering plugin.
- **Preset editor offers gendered variants only for the salutation**;
  the data model genders all prose fields (variant lists), consumers
  fall back to variant [0].
- **Payment terms**: `None` = fallback wording applies, empty string =
  deliberately none (deselect checkbox suppresses the fallback);
  `date_due = NULL` is the single representation of "no due date";
  cancellations never carry a payment line.

## 2026-07-08

- **gbrief2 is the reference template**: new invoice-facing features are
  not done until it renders them; the conformance suite enforces
  declared features for every template. The gen1 g-brief fork became
  LEGACY the same day (purged 2026-07-10).
- **Cancellations are terse correction documents** (§ 31 Abs. 5 UStDV):
  the formatted reference label imports the original's content; body,
  footer, salutation and valediction are NOT copied. Optional prose can
  be added through the cancellation form (deselected by default).

## 2026-07-09

- **Item quantities**: amount becomes the price per unit, line totals
  quantize per line, all-or-nothing per invoice (schema-enforced, not a
  DB constraint - a `mixed_item_types` template capability may lift it
  later).
- **Item presets are strictly individual records.** REVERSAL of a
  same-day rows-bundle design: the bulk editor is authoring convenience
  only (every non-blank row saves as its own preset, named by its
  description); one pick inserts one item.
- **The item "type" is the captions CONTENT** (`{quantity, desc,
  amount}`, trimmed); headers live invoice-level (`item_headers`),
  frozen at issue, and the type binds only while items exist.
- **Cancellations print no item lines and no header row**; items stay
  copied in data so the per-rate negated VAT breakdown prints (§ 17
  UStG on the recipient side).
- **`invoice.tax_ids` retired from the template contract**: the named
  slots `issuer_tax_id`/`customer_tax_id` are the contract, with
  `label` (short) and `label_long` (party-disambiguated, VAT ids only -
  missing elsewhere ON PURPOSE: misuse fails loudly at render time
  rather than silently printing the short label).
- **Tax-id naming unified on "issuer"** (kind `issuer_vat_id`, function
  `resolve_tax_ids`): the issuer/supplier vocabulary mix had produced a
  real template bug.

## 2026-07-10

- **Deletion keys on the claimed sequence position** (`seq_position`),
  not on any date: issue dates are caller-chosen, and a consumed draft's
  `date_created` predates its issue - only the counter's own order is
  ground truth for returning a position.
- **Delete-last stays allowed but warns loudly** (GoBD/§ 14b, number
  reuse, "use a Stornorechnung") - user decision over blocking it.
- **`date_created` is stamped at issue**: the issued invoice is a new
  document, not the draft it evolved from.
- **Failed LaTeX compiles return the complete compiler output** to the
  frontend - justified at the time by an operator-trusted deployment.
  REVERSED 2026-07-11 (below).
- **One error envelope**: `errors` = 422 field map, `error` = string
  everywhere else; 412 abolished (state/render failures are 409); all
  DELETEs return 204; drafts got their own collection
  (`/api/invoices/drafts`) instead of a body flag.
- **Login throttling in-process** (5 failures / 5 minutes per username,
  registry-scoped), dummy argon2 verify for unknown usernames, sliding
  24h ticket expiry. Reverse-proxy rate limiting remains recommended on
  top.
- **Purged pre-release** (greenfield rule): legacy `latex_gbrief`
  (~660 lines), dead `users.invoice_nr_pattern_per_client`,
  `langs_interface` refdata, inert `retry.attempts` ini setting.
- **Docs restructured**: TEMPLATES.md (plugin/render contract),
  HISTORY.md (gen1 review archive), DECISIONS.md (this file);
  ARCHITECTURE.md slimmed to current-state design; VAT.md strictly
  law <-> model <-> enforcement.

## 2026-07-11

- **Compiler output goes to the server log, not the response.**
  Reversal of 2026-07-10: the system is multi-USER by design (isolated
  accounts, per-user plugin scoping), and templates are
  operator-deployed - a non-operator user gains nothing from server
  paths and TeX internals. Failed compiles now log the full compiler
  conversation via the `ims` logger (stderr -> uwsgi -> journald in the
  intended production setup) and the API response carries only the
  distilled `!`-marker error lines. If per-user debugging is ever
  wanted, gate the full output on the admin flag when the admin
  machinery lands.

- **Payment reminders are preset-named, not enum-leveled.** A Mahnung is
  form-free and creates default by itself (§ 286 BGB; § 271: due
  immediately; verified 2026-07-11), so IMS invents no escalation enum:
  reminder-flagged text presets prefill the letter, the preset NAME is
  the escalation label and subject. Notices store only frame data + the
  frozen PDF (no prose, no source - decision: the record is what went
  out). No default interest or damages (out of scope by decision; also
  keeps notices strictly outside the VAT/numbering pipelines).
- **`invoices.remind_after` schedules the offer**: initialized to the
  printed due date, or issue + 30 days for invoices without one (an
  approximation of the latest point default begins, § 286 Abs. 3 -
  WITHOUT stamping a date_due the user chose not to print). NULL =
  muted; snoozing and each created notice bump it.
  (Corrected 2026-12-04: this said "the implicit statutory due point".
  The 30 days are no payment term: without an agreed time, payment is
  due immediately (§ 271 Abs. 1 BGB), and § 286 Abs. 3 only caps how
  long default can be delayed without a Mahnung - "spätestens", counted
  from due date AND receipt of the invoice, against consumers only if
  the invoice pointed that out. Issue + 30 is slightly early by the
  delivery time, as IMS does not record receipt. Waiting 30 days before
  offering a reminder is an IMS courtesy, not a legal requirement: a
  Mahnung is possible as soon as payment is due, § 286 Abs. 1.)
- **The reminder offer is dashboard cards + an inline detail composer,
  never a modal** (user preference): one concise card per overdue
  invoice (`/api/invoices/reminders-due`) summarizing client / amount /
  days overdue with create-now / mark-paid / not-now / never actions;
  the detail page carries the fuller inline authoring form.
- **No deadline on payment reminders.** CORRECTION of the initial
  design (which let a notice print a 'new payment deadline'): once the
  due date passed or a reminder went out, payment is expected
  IMMEDIATELY - a printed grace deadline would weaken the default
  already in force. Purged: payment_notices.date_deadline, the
  ::date_deadline:: placeholder, and the deadline/no-deadline wording
  variants (the reminder body is one self-contained sentence now). The
  only schedule that exists is the internal invoices.remind_after -
  when to nag the USER again, never printed.
- **Notice deletion follows the history**: only the most recent notice
  may be deleted (later letters freeze ::reminder_count::/::ordinal::
  of the history they were written into; removing a middle one would
  falsify them). Same-timestamp peers are all deletable - deliberately
  not pedantic. Deletion rewinds invoices.remind_after to the previous
  notice's retreat, or to the pristine anchor when none remain; an
  explicit mute survives (user decision, not bookkeeping).
- **`invoice_sequences` re-affirmed against a normal-form challenge.**
  The table's content is redundant (`last_seq` ≈ MAX(seq_position));
  its ROW is the serialization point, and a lock cannot be derived.
  Derive-on-the-fly (COUNT/MAX + 1) hands two concurrent issuers the
  same position; with client-prefixed numbers (lawful, and deliberately
  allowed by the generator contract) the strings differ, the
  `(user_id, number)` unique index sees nothing, and the year ends
  5, 5, 7 - a silent gap, § 162 AO estimation risk at audit. Rejected
  alternatives: UNIQUE on seq_position (positions restart yearly and
  the business year is not a column - would need materializing one);
  a never-restarting global position with a unique index (optimistic,
  closes issue-vs-issue but not delete-vs-issue: different values never
  collide, the released position is skipped - gap again); table/DB
  locks (dialect-specific, serialize unrelated writes); SERIALIZABLE +
  request replay (PostgreSQL-only detection, retry machinery on every
  path). The one-row UPDATE is the smallest primitive identical on
  SQLite and PostgreSQL. `seq_position` stays as the snapshot of the
  claimed fact (otherwise recoverable only by inverting a generator
  plugin at the right version). Two revisit triggers, one per freedom:
  (a) restricting generators to position-injective output makes the
  `(user_id, number)` unique index sufficient and both artifacts
  droppable; (b) forbidding invoice deletion entirely (Storno as the
  only instrument) makes the table droppable while generators stay
  free - `seq_position` then never restarts, carries
  `UNIQUE (user_id, seq_position)`, and guards the position itself
  regardless of what the plugin prints; delete-vs-issue was the only
  race that constraint cannot see. Price of (b): retry-on-conflict on
  every claiming path (pyramid_tm request replay suffices; a missed
  retry is a 500, never corruption) and the per-year rank becomes a
  derived value whose durable record is the printed number. Both
  freedoms were kept; the counter is the cost of keeping both.

## 2026-07-12

- **Internal note per invoice (`invoices.comment`)**: one free-text
  column, IMS-only. Deliberately OUTSIDE the document pipeline: not in
  the render context, no placeholder substitution, no preset/prefill
  chain, not copied to cancellations or periodic-issued invoices
  (notes are per-document facts; "edit as new" does not copy it
  either). Editable wherever drafts are editable (the form), frozen
  with the rest once issued (no PATCH path - revisit if post-issue
  notes ever become a need). Surfaced as a plain card on the detail
  page and a presence badge ("note", tooltip = the note) on the list;
  the badge is NOT part of stateBadges - it marks presence, not
  payment state.
- **Reminder presets: subject split from the catalog name.** The preset
  NAME had doubled as the letter's printed subject; now `strings.subject`
  (a plain, ungendered prose field, reminder presets only in the UI)
  defines the subject and the name only labels the preset in dropdowns.
  No deselect checkbox for the subject - a letter without one is not a
  supported outcome, so empty simply falls back to the catalog default
  (`doc_label.reminder`), same three-state contract minus the null
  state. BEHAVIOR CHANGE for existing reminder presets: their name no
  longer prefills the subject - without a subject filled in, the
  catalog default applies (greenfield rule: no field installations).
  No schema migration (the field lives in the strings JSON).
- **Internal notes for both preset catalogs** (`text_presets.comment`,
  `item_presets.comment`): the same IMS-only note invoices and clients
  already carry (invoices.comment / clients.notes). Deliberately a
  COLUMN, not a strings/headers key - those JSON structures hold
  document text; the note must live apart from anything that can print.
  Presentation streamlined as the entry's description: a muted second
  line under the name in the catalog lists, an "Internal note" textarea
  at the bottom of both editors. Item presets: no note field in BULK
  authoring (notes are per-preset; add via edit) - and the bulk list
  got its own four-column grid (item-preset-rows), fixing the
  pre-existing 2x2 cell wrap under the two-column client-rows class.
- **One internal-note idiom everywhere** (follow-up): `clients.notes`
  renamed to `clients.comment` (SQLite `RENAME COLUMN`, data kept) so
  every note-bearing record - invoices, clients, text presets, item
  presets - carries the same column name, API field, "Internal note"
  label, two-row textarea and the identical hint ("Stays in IMS - never
  printed on any document. Placeholders are not substituted here.").
  Lists show the note as a muted description line under the name
  (clients now too); the invoice list keeps its badge+tooltip because
  its rows already carry state badges and an extra line would fight
  them. Breaking API rename - fine pre-release (greenfield rule).
- **Internal note for periodics too** (`periodics.comment`): same idiom
  (column, "Internal note" field below the separator, description line
  in the list). Editable like the name even while the schedule is
  frozen - the note is bookkeeping, not schedule.
- **Client detail page dropped.** Every entity except invoices edits
  straight from its list; the client detail view was the odd one out
  and added nothing the edit view cannot show. The list (and the
  invoice page's recipient card) now jumps directly to
  /clients/{id}/edit; Delete moved into the edit form (protected
  clients still 409). Purged with it (greenfield rule): the
  /api/clients/{id}/summary endpoint and the per-client doughnut chart
  - the detail page was their only consumer. Revisit trigger: if a
  per-client statistics view is ever wanted, resurrect the summary
  endpoint from git/DECISIONS rather than bolting the chart onto the
  edit form.
- **Edit-last, the deletion rule's sibling.** The invoice holding the
  highest claimed position of the current business year may be EDITED:
  PUT on an issued invoice runs an atomic release-and-reissue on the
  same row (position handed back, full pipeline re-run, same position
  reclaimed - number kept, no gap possible; rollback on any failure
  leaves the original intact). Same eligibility as deletion, same loud
  GoBD/§ 14b warning (banner + confirm): a cancellation plus a new
  invoice is usually the correct instrument; edit only slips that never
  reached anyone. Cancellations are not editable (content derives from
  the original). date_cleared stays PATCH's domain; an explicit
  reminder mute survives, a notice history rewinds the offer. Preview
  is hidden in edit mode (it would peek the NEXT number, not the one
  being reclaimed).
- **Example presets seed the first user** (`data/starter/{de,en}.json`,
  `ims-initialize-db`, opt-out via --no-examples): the shipped starter
  catalog demonstrates what the built-in defaults cannot - reminder
  presets with printed subjects, item presets with column captions and
  quantities - every entry carrying an internal note ("example - adapt
  or delete freely"). Both languages are seeded (the invoice form
  filters by invoice language; the locale is unknown at init time).
  Entries are validated through the SAME marshmallow schemas the API
  uses, so the files cannot drift from the contract (pinned by test).
  Content derives from the author's own working presets, translated
  for the English set. Deliberately first-user-only for now; if
  follow-up users should get examples too, serve the same files via
  refdata and offer a "create examples" button on the empty preset
  pages.
- **`invoices.code` renamed to `invoices.intermediate`**: the column
  stores the intermediate representation the render step produced
  (e.g. LaTeX source) before compiling the final document - "code" was
  gen1 vocabulary and said nothing. Plugin contract unchanged
  (`render(ctx) -> (source, final)`); the column is never dumped
  through the API. Dev DB migrated via RENAME COLUMN (data kept).

## 2026-07-18

- **v0.1.0 - first release; migration history reset.** 0.0.1a turned
  out to be internal only: no device ever shipped, every installation
  was a dev install and is wiped. So the 0.0.1-alpha data-preservation
  decision below (2026-07-13) is REVERSED. The five dev-era Alembic
  revisions (42748f980612 and the four after it) are collapsed into a
  single fresh baseline 1652e6cb0742 ("v0.1.0 initial schema"),
  autogenerated from the models and verified faithful: empty
  autogenerate reports no operations, and the built schema equals the
  old head except for migration-only column ordering and the
  `users.einvoice` backfill server_default (a migration device the
  model does not declare). There is NO upgrade path from before v0.1.0;
  the data-preserving per-change convention applies from here on
  (CLAUDE.md / DEVELOPMENT.md updated). Package version 0.0.1a0 -> 0.1.0.
  The OpenWrt deployment seed (ims.sqlite.seed, in the openwrt-ims feed)
  was regenerated at this baseline with the example presets and the
  first user (login username/password).

## 2026-07-13

- **0.0.1-alpha.** The pre-release era ends: installations exist, user
  data survives from here on. Revision 42748f980612 ("initial schema")
  is the FROZEN baseline - never regenerate it; every schema change now
  ships its own Alembic revision with a data-preserving upgrade path in
  the same commit (CLAUDE.md/DEVELOPMENT.md updated; the greenfield
  purge-freely allowance for stored data ends with it). Before
  tagging, the dev database - evolved by hand-applied ALTERs - was
  reconciled against the baseline (missing NOT NULLs on
  item_presets.quantities / text_presets.reminder, missing
  ix_item_presets_user_id) and verified drift-free via an empty
  autogenerate. Package version 2.0.0.dev0 -> 0.0.1a0 (the "gen2"
  numbering was aspirational; the tag says what it is).
- **E-invoice groundwork (minimal data prep, no XML generation yet).**
  EN 16931 needs three things IMS lacked; all landed data-only:
  (1) per-line UN/ECE Rec 20 unit codes (BT-130): `invoice_items.unit`
  + `item_presets.unit` prefill, validated against
  `data/unit-codes.json` - the Rec 20 list mirrored VERBATIM from
  KoSIT's XRepository (rec20_3, the list the XRechnung validator
  enforces; refresh procedure in DEVELOPMENT.md). Served via refdata,
  entered through a datalist; NULL defaults to C62 ("one") at mapping
  time. Units ride the render context (`line_items[].unit`, raw code) -
  no template prints them today.
  (2) one-sum invoices have no line, but the XML requires one with an
  item name (BT-153): `invoices.amount_desc` names the synthetic
  lump-sum line (quantity 1, unit LS - constants, deliberately not
  selectable). Never rendered on paper documents.
  (3) `invoices.einvoice` (BLOB) prepared for the frozen CII XML once
  generation lands. Deliberately OUT of the minimal scope: BT-10
  buyer reference / Leitweg-ID (strict-CIUS/B2G only), requiredness of
  client email / seller phone (enforced by the future generator, not
  the forms), any XML generation. First per-change Alembic revision of
  the 0.0.1a era (45585ccc69dc), applied to the dev DB via upgrade.
- **Reference-data provenance documented, sources refreshed**
  (`data/SOURCES.md`, reviving gen1's `sources.txt` convention): every
  vendored file lists source, license and refresh URL. country-codes:
  gen1's data.okfn.org JSON is gone upstream - the canonical
  distribution is now the CSV from github.com/datasets/country-codes
  (ODC-PDDL-1.0), vendored verbatim, parsers adapted to the renamed
  columns (CLDR display name, ISO4217-* fields, comma-joined
  multi-currency territories). vat-rates: refreshed from adamcooke v2
  (data ~2015) to its successor ibericode/vat-rates v4 (MIT) - dated
  effective periods, picked at load time; EE 24% and FI 25.5% arrive
  with it (DE unchanged 19/7). unit-codes: KoSIT rec20_3, no explicit
  license (public administrative data; the underlying UNECE
  recommendation is freely usable).
- **UI localized wholesale: English + German.** REVERSAL of the
  2026-07-04 English-only decision, through its own revisit trigger
  ("as one project, never per-string"). UI strings moved into flat
  catalogs `data/l10n/ui/{en,de}.json` - deliberately separate files
  from the document catalogs (product wording vs document wording, no
  user-facing rewording expectations). Mechanics: language part of
  locale_interface selects the catalog, Accept-Language for anonymous
  pages; English merges as per-key fallback; Jinja reads `ui[...]`,
  app.js reads bootstrap.i18n via `t(key, vars)`. The German catalog
  uses invoicing Fachsprache (Dauerrechnungen, Positionsvorlagen,
  Zahlungsziel, Nummernkreis, Stornorechnung, vorschüssig/
  nachschüssig); the English catalog sheds the German loanwords the UI
  had mixed in (Zahlungserinnerung/Mahnung -> payment reminder/dunning
  notice). Out of scope, revisit trigger noted: server-generated API
  error messages and marshmallow validation messages stay English
  (localizing them means an error-code contract, not strings). Pitfall
  encoded in ARCHITECTURE.md: Alpine x-for loop variables must not be
  named `t` (shadowing the lookup helper). Browser tests assert
  wording-free via l10n.ui_string.

## 2026-07-13 (e-invoices)

- **E-invoices ship as ZUGFeRD 2.3 hybrids, profile XRECHNUNG.** The
  template pipeline's PDF/A-3 with an XRechnung-conformant CII XML
  embedded (xrechnung.xml, AFRelationship /Alternative, Factur-X XMP
  extension) - the XRechnung CIUS is a restriction of EN 16931, so the
  document is EN 16931-conformant by construction and fulfils the
  German B2B mandate (§ 14 UStG, verified). B2G is explicitly out of
  scope (portals want naked XML + Leitweg-ID; the stored bare XML and
  its download endpoint are the escape hatch). The naked-XML XRechnung
  route was deliberately not taken (user decision: hybrid).
- **Per-user toggle, default off, NOT year-frozen** - the duty is per
  transaction (§ 14 Abs. 2), mixing e-invoices and sonstige Rechnungen
  within a year is the normal case. No per-client override (user
  decision): with the toggle on, EVERY issue must satisfy the CIUS
  requiredness - client e-mail (BT-49) and buyer reference (BT-10,
  new column clients.buyer_reference), own phone and IBAN (BR-DE),
  one-sum invoices need their line description; enforced BEFORE the
  number claim, and client saves refuse missing fields while the
  toggle is on. Existing clients surface gaps at the next issue/edit.
- **PDF/A-3 comes from the templates themselves** (pdfx a-3b via a
  filecontents-written xmpdata block - probed compatible with g-brief2
  and scrlttr2), declared as features["pdfa3"] and gated on the
  DECLARATION, not on mimetype sniffing or runtime PDF/A validation
  (not worth the baggage; the conformance suite compiles for real).
  Non-capable templates stay visible but disabled in the picker.
- **Stornorechnungen: type 384 with negative amounts + BG-3 reference**
  (not 381 credit notes, which demand positive amounts and would
  contradict the printed PDF inside the same hybrid). Cancellations
  inherit amount_desc so their synthetic line stays named.
- **VAT category mapping lives in VAT.md § 7a**; exemption reasons are
  the SAME catalog notices the paper document prints. Category O
  invoices omit VAT identifiers (BR-O), sellers identify via
  Steuernummer/FC.
- **Maintenance accepted**: the XRechnung guideline URN is version-
  pinned and needs periodic bumps; full conformance (KoSIT validator,
  veraPDF) is a documented manual acceptance step - the suite pins
  structure, mapping and hybrid markers. New dependency pikepdf (MPL-2.0,
  vetted 2026-07-13) for attachment + XMP surgery.
- **PDF/A baggage is conditional** (amendment, user decision): the
  templates gate the pdfx block on a new render-context flag
  `invoice.einvoice` (= the user's setting; previews follow it, so a
  preview matches what will be issued). Plain users' documents are
  ordinary PDFs again - the incidental all-documents-are-PDF/A upgrade
  from the first cut was dropped in favour of lean compiles.
  features["pdfa3"] now means CAN-when-asked, not always-does
  (TEMPLATES.md updated); pinned by a test asserting the absence of
  PDF/A markers while the toggle is off.

## 2026-07-13 (VAT-ID verification)

**Client USt-IdNr. verification via BZSt eVatR, not VIES.** The user
asked for VIES-based validation from the client editor and the invoice
form; implemented against the BZSt eVatR REST API instead (accepted
alternative offer). Reasons:

- **Legal value**: eVatR is the qualified confirmation of § 18e UStG -
  the procedure whose documented outcome supports Vertrauensschutz for
  intra-Community supplies (§ 6a Abs. 4 UStG). A VIES lookup proves
  only that the id existed; it carries no such weight for a German
  supplier.
- **Authority-side comparison**: eVatR compares the submitted
  name/street/ZIP/city against the member state's register and answers
  per-field match letters (A/B/C/D) - no fuzzy string matching in IMS
  against inconsistently formatted VIES payloads.
- **Accepted limitation**: eVatR confirms FOREIGN EU ids only and
  requires the requester's own German USt-IdNr - a fit for the target
  audience (German businesses); both preconditions are guarded with a
  stated reason (422). German client ids stay uncheckable
  (the button does not even appear for DE ids).

Semantics:

- **Explicit button, never implicit**: strong offline focus stands;
  this is the ONLY outbound network call in IMS and it runs solely on
  button press. README's offline claim carries exactly this qualifier.
- **Tri-state persisted verdict** on the client (`vat_check_status`,
  `vat_check_at`, `vat_check_result` - the full response is archived
  as documentation of the confirmation): verified (valid, no B),
  unverified (valid, mismatches shown per field), failed (id invalid).
  Transport failure is NOT a verdict - 502, nothing stored.
- **Reset on edit**: saving a change to any attested field (vat_id,
  names, entity, street, house number, ZIP, city) clears the stored
  verdict; unrelated edits keep it. The client editor's verify button
  saves first - the confirmation always attests what is stored.
- **Advisory only**: issuing neither requires nor consults the status;
  reverse-charge enforcement remains presence/format of identifiers
  (VAT.md § 2.2a documents the whole feature).
- **Out of scope** (deliberate): VIES fallback for DE→DE or non-German
  requesters, automatic re-verification, verify-at-issue-time hooks.

## 2026-07-13 (VAT-ID verification, amendment: browser-issued)

**The eVatR call moved from the server into the browser** (user
decision, same day as the feature landed). The original cut had
`services/vatcheck.py` POST to the BZSt from the Python process, which
made the IMS host the one machine needing outbound HTTPS. The user
verified that the eVatR API answers CORS preflights with
`Access-Control-Allow-Origin: *` (POST allowed, all headers) - the
BZSt deliberately permits browser calls - so the flow is now:

- app.js queries the BZSt directly on button press (no credentials,
  so the CORS wildcard applies) and hands the RAW response to
  `/api/clients/{id}/vat-check`;
- the endpoint keeps all guards, validates the payload's shape before
  archiving (flat scalar object, `evatr-*` status, A-D match letters,
  size cap - nothing implausible becomes § 18e documentation) and
  derives the verdict server-side in `services/vatcheck.py`;
- transport failures stay browser-side: an error message, no POST,
  nothing stored (the former 502 path is gone, as is all urllib
  plumbing - the server makes NO network calls, full stop).

Won: the server's offline claim is unconditional again; the realistic
deployment (host in a closed network, workstations with internet)
works. Accepted trade-off, eyes open: IMS archives what the browser
CLAIMS the BZSt answered. This is a smaller downgrade than it sounds -
BZSt responses are unsigned, so a server-fetched archive is equally
self-recorded, and users can only write to their own clients. The
browser test stubs `window.fetch` for the eVatR URL (the suite still
never touches the network); API tests submit canned raw responses.

## 2026-07-13 (LaTeX fonts: Latin Modern for embeddable outlines)

**Both invoice templates (and the g-brief2 reminder) now load
`\usepackage[T1]{fontenc}` + `\usepackage{lmodern}`.** Previously they
loaded neither, leaving the default OT1 Computer Modern plus, via the
kernel's TS1 support and German typography (babel ngerman, csquotes
quotes, small-caps letterhead), EC/TS1 companion faces (`tcrm…`,
`ecrm…`) that exist only as Metafont-generated **PK bitmaps**.

Why this matters beyond aesthetics:

- **PK bitmaps are invalid in PDF/A.** A PDF/A-3 e-invoice that embeds
  bitmap fonts is not conformant, so the e-invoice output was not
  actually valid PDF/A. Latin Modern ships Type-1 outlines for the T1
  and TS1 encodings, which embed as real font programs - a
  precondition for PDF/A-3. (Full conformance still depends on the
  OutputIntent/XMP that pdfx provides and should be confirmed with
  veraPDF; that remains a documented manual step. This change removes
  the font blocker, which was the concrete defect.)
- **It makes offline, compiler-free rendering possible.** PK fonts are
  generated on demand by Metafont into a writable cache. With outline
  fonts the document needs no font generation at render time - relevant
  for the OpenWrt port (read-mostly target, no Metafont packaged) and
  simply faster/cleaner everywhere.

Discovered while porting IMS to OpenWrt: the cross-built pdfTeX (which
cannot silently fall back to PK generation) refused to render until the
fonts were outline. On the developer host the fallback was invisible
because Metafont + a writable cache were present, which is why the
latent PDF/A issue went unnoticed.

## 2026-07-13 (pikepdf floor lowered to 8 for the OpenWrt port)

**`pikepdf>=10` -> `pikepdf>=8`.** pikepdf 9 switched its binding layer
from pybind11 to nanobind and its build from setuptools to
scikit-build-core. On a desktop that is invisible (wheels exist), but
cross-compiling it for OpenWrt means building a nanobind/CMake extension
under scikit-build-core - a large, uncharted effort. pikepdf 8.x (last
pybind11 release, 8.15.1) cross-compiles with the setuptools + pybind11
toolchain OpenWrt already has, against libqpdf.

The e-invoice hybrid uses only long-stable pikepdf API (`open`,
`AttachedFileSpec`, `Name`/`Array`, `make_indirect`, `open_metadata`),
present since 8.0, so nothing in `services/einvoice.py` changes. The
developer environment may keep a newer pikepdf; the floor just no longer
forbids the version the OpenWrt package ships. Revisit if the e-invoice
code starts needing a 9+/nanobind-only API.

## 2026-07-13 (form error handling: naming + a no-silent-failure guard)

Unified how forms surface server errors, after a validation error on a
field with no inline element (the invoice `amount_desc`) failed with no
visible highlight.

- **Naming:** the general error banner is `this.error` in every Alpine
  component; the per-field dict is `this.errors`. Previously the banner
  was `this.error` in some components and `this.alert` in others - three
  names (`error`/`alert`/`errors`) for two concepts. (Kept `error` for
  the banner per the maintainer's call, though it stays one character
  from `errors`; the guard below is what actually prevents the failure
  mode.)
- **No silent failure (the real fix):** `parseError` now builds the 422
  banner from the actual field messages instead of a generic "Please
  check the highlighted fields." So a validation error is always
  readable even when a field lacks its own inline error element - the
  systemic guard, not just per-field patches.
- **Coverage:** every field that can return a 422 has an inline
  `field-error` bound to `errors.<field>`. Added the two that were
  missing: invoice `amount_desc` and settings `name_first`. Fields that
  never validate (prose `salutation`/`body`/..., internal `comment`,
  UI toggles) deliberately have none. Line items still surface via the
  general `errors.items` box (per-cell highlighting is future work).
- Every form submit handler sets both `errors` (inline) and `error`
  (banner); the invoice-form preview goes through the same `_submit`.

## 2026-07-14 (Argon2 memory cost: lower default + per-deployment setting)

- **Argon2id `memory_cost` default 64 MiB -> 32 MiB, and made
  configurable** via the `ims.argon2_memory_cost` app setting (KiB). The
  64 MiB library default risks OOM on small-RAM OpenWrt routers - not only
  when hashing but on every login, since Argon2 reads the cost from the
  stored hash and re-allocates it to verify. 32 MiB with the unchanged
  t=3/p=4 stays well above the OWASP Argon2id minimum. `configure_hasher()`
  in security.py applies the setting; it is called from the app factory
  (`main`) and from `ims-initialize-db` (which hashes outside the app), so
  both the running service and the seed creation honour it. time_cost and
  parallelism are not exposed yet - add them the same way if a device
  needs them.
- Consequence for the OpenWrt port: the image's pre-seeded database is
  generated with this cost, and production.ini ships `ims.argon2_memory_cost
  = 32768`. An existing hash keeps the cost embedded in it, so changing the
  setting only affects newly created/changed hashes - the seed had to be
  regenerated for the shipped `admin` hash to be 32 MiB.

## 2026-07-14 (packaging: UI translations missing from the wheel)

- **`[tool.setuptools.package-data]` `data/l10n/*.json` -> `data/l10n/**/*.json`.**
  The non-recursive glob shipped `data/l10n/{de,en}.json` but silently
  dropped the `data/l10n/ui/` subtree, so any *wheel* install (not just
  OpenWrt) lacked the interface translations; `ui_languages()` then crashed
  the first rendered view with FileNotFoundError on `.../data/l10n/ui`. The
  editable dev install reads from `src/` and masked it. Made the glob
  recursive to match the `static/**/*` and `plugins/**/*` entries and to
  catch any future nested l10n data.

## 2026-07-14 (validation banner: generic pointer, not echoed messages)

- **The error banner no longer concatenates every field's raw message.**
  That produced meaningless strings like "Length must be between 5 and 64.
  Length must be between 8 and 128." with no field context. The banner now
  shows one generic pointer (`error.validation`: "Please correct the
  highlighted fields below."); the inline per-field errors carry the detail
  and description, as they already did.
- **No-silent-failure is preserved, by a different guard.** 1c713c8 echoed
  messages in the banner precisely so a field lacking an inline slot was not
  silent. Every actual form field now has an inline slot, so the banner
  instead surfaces only the messages for 422 keys that are NOT single form
  fields and thus have no slot: currently `user` (account-level, e.g. a
  missing seller IBAN/phone for e-invoices, keyed to the settings not the
  form), plus marshmallow's `_schema`/`""` global keys. parseError lists
  these in FIELDLESS.
- Partial reversal of 1c713c8 (drops the "banner echoes all messages"
  guard) while keeping its inline-coverage and error-naming work.

## 2026-07-14 (e-invoice seller preconditions enforced at settings-save)

- **Enabling `user.einvoice` now requires the seller data it depends on
  (a phone or mobile number, and an IBAN) at settings-save time**
  (`schemas.user.check_einvoice_requirements`), reported on the `phone`
  and `iban` fields (both keys reported together). Previously the toggle
  could be saved on with those fields empty and the gap only surfaced at
  invoice-issue time as a `user`-keyed banner error.
- **Consequently the seller checks were removed from
  `issuing._check_einvoice_requirements`.** The save-time invariant
  ("einvoice on => phone/mobile + IBAN present", and they cannot be
  cleared while on) means the issue path never has to re-check the seller.
  The per-invoice / per-client checks (PDF/A-3 template, client e-mail +
  buyer reference for legacy clients saved before the toggle, a named
  line, BR-CO-25 due date/terms) STAY at issue time - they cannot be
  preconditioned in the seller's settings.
- The `user` error key is therefore no longer emitted; dropped from
  parseError's FIELDLESS (which now covers only marshmallow's
  `_schema`/`""` globals). Generic non-field errors on the invoice form
  (e.g. a template compilation failure) are unaffected - they arrive as
  `err.data.error`, not a 422 field map.
- Existing installations: a user already on `einvoice` without the data
  cannot save settings until they fill it (they were relying on the
  issue-time message before); no stored data is invalidated.

## 2026-07-14 (blocking overlay while the invoice template renderer runs)

- **A non-dismissable full-screen overlay is shown while the invoice
  template renderer runs** (preview and issue), regardless of engine.
  Rendering can be slow on small targets - concretely, the LaTeX/pdfTeX
  engine on a 128 MB OpenWrt router takes minutes on a PDF/A-3 invoice and
  thrashes memory; a future engine (e.g. a web/HTML-based one) could be as
  slow or slower - so the user needs a clear "work in progress" signal. The
  wording is deliberately engine-agnostic ("Rendering the invoice…"), not
  LaTeX/PDF-specific.
- Gated centrally in the `api()` helper (app.js): it shows the overlay for
  `/api/invoices/preview` and any `*/issue` endpoint - the only requests
  that render a template - and hides it in a `finally`. No per-call-site
  plumbing; the fast text engine merely makes it flicker. Overlay markup in
  layout.jinja2; string `render.busy`. The overlay text is kept generic and
  free of engine/output ("PDF") detail or hardware caveats - noise to the
  user; the slowness rationale lives here, not on screen.

## 2026-07-14 (previews skip PDF/A-3)

- **The pdfx (PDF/A-3) wrapper is gated on `einvoice and not draft`, not
  just `einvoice`**, in both LaTeX templates (the xmpdata metadata block and
  `\usepackage[a-3b]{pdfx}`). A preview is always a draft; PDF/A-3
  conformance is invisible on screen and only matters for the issued
  document, and the pikepdf XML-embed was already draft-gated
  (`issuing`, `user.einvoice and not invoice.draft`). So previews for
  e-invoice users no longer pay the pdfx cost (sRGB intent embedding,
  glyph-to-unicode maps, XMP) - a large share of render time on small
  hardware. The issued invoice (draft=False) is unchanged: full PDF/A-3.

## 2026-07-15 (amount_desc: prose placeholder, streamlined labels, checkbox)

- **`amount_desc` (the one-sum line name) is now a prose placeholder
  (`::amount_desc::`) and the shipped lump-sum body default uses it**
  (`prose_default.body_lump_sum`: "es wird folgende Leistung in Rechnung
  gestellt: ::amount_desc::"). Direction deliberately INVERTED from the
  alternative (deriving the XML line name from the prose): the user enters
  the supply description once, structured; it then prints in the body AND
  names the e-invoice line (BT-153), so the paper wording and the XML can
  not diverge - and the § 14 Abs. 4 Nr. 5 description requirement is met by
  one entry. No canned prefill for the field itself: a generic constant
  would pass BR-25 but fail Nr. 5 (see VAT.md § 1/§ 7a).
- The lump-sum body variant lives only in the l10n BASELINE layer, keyed
  off "item table empty" exactly like `payment_terms_no_due` keys off the
  due-date checkbox (`fillDefaults`; a watcher on `inv.items.length` swaps
  it, the autoFilled/conflict mechanics apply unchanged). Text presets keep
  a single `body` for both modes - a preset body beats the baseline as
  usual and is never bypassed.
- **Labels streamlined to one term**: per-item description and the one-sum
  field both read "Positionsbezeichnung" (de) / "Item description" (en) -
  `item.desc`, `invoice.amount_desc`, `ipreset.*` follow. Previously the
  same concept read "Beschreibung"/"Description" per item but
  "Positionsbezeichnung"/"Line description" per invoice, which users found
  unclear.
- **`amount_desc` is optional via a checkbox** (mirroring the prose
  checkboxes: unchecked = cleared, submitted null), but **forced on and
  marked `:required` while `user.einvoice` is enabled** - e-invoices need
  the named line (enforced at issue since 45585ccc69dc, unchanged). The
  field hint explains the e-invoice rationale and the placeholder.

## 2026-07-15 (e-invoice visibility: labeled downloads, explicit statement, badges)

- **The e-invoice property is now stated, not inferred.** The bare-XML
  download endpoint and button existed (2026-07-13, e-invoice groundwork)
  but the UI never said WHICH kind of document one was looking at:
  - Detail download buttons, guarded on `has_einvoice`: the PDF button
    reads "Download e-invoice PDF" / "E-Rechnung (PDF) herunterladen" for
    e-invoices (plain "Download" otherwise); the XML button reads
    "Download (XRechnung only)" / "Nur XRechnung (XML) herunterladen"
    (was the ambiguous "Download XML"). "XRechnung" is kept as a proper
    noun in English - it is the standard's name, there is no translation.
  - The detail Details card states it explicitly either way ("E-invoice:
    yes - embedded XRechnung XML (hybrid PDF/A-3)" / "no") - the reader
    should not have to infer the answer from a button's presence.
  - An "E-Rechnung"/"E-invoice" badge (text-bg-info) appears in the
    detail badge row and the invoice list rows. It is rendered NEXT TO
    stateBadges(), not inside it - it is a document property, orthogonal
    to payment/cancellation state (same idiom as the note badge), and
    stateBadges()' early returns and the dashboard's stateBadge(inv)[0]
    stay untouched.
- No backend change: `has_einvoice` was already serialized in list dumps
  and the endpoint (404 for non-e-invoices) already tested.

## 2026-07-15 (refinement: one Download button with a parts dropdown)

- Supersedes today's two-labeled-buttons layout, which made the header
  buttons too wordy: the detail view has ONE "Download" button that always
  downloads the document itself (for e-invoices that IS the hybrid PDF).
  E-invoices additionally get a Bootstrap split dropdown listing the parts:
  "E-invoice PDF (hybrid)" and "XRechnung XML only" (menu items, so no
  "Download" prefix needed). Plain invoices show no dropdown at all.
  Bootstrap's dropdown data-api is event-delegated, so it works inside the
  Alpine x-if template that stamps the toggle in only for e-invoices. The
  explicit e-invoice facts row and the badges are unchanged.

## 2026-07-15 (detail facts card: number on top, sectioned)

- The Details card's facts list is sectioned by full-width rules into
  identity (invoice number, monospace, on top), business facts (dates,
  amounts, treatment) and document format (template, e-invoice yes/no).
  Implemented as ONE dl grid with spanning `role=separator` divs
  (.facts-sep), not three separate dls - separate grids would each size
  their own label column and break the vertical label alignment.
- The number value is emphasised (bold, monospace) and carries
  `user-select: all` (.select-all): any click selects the full string,
  spaces/dashes included, so it copies whole without a text-field
  impersonation. Pure CSS; no JS selection handling.

## 2026-07-15 (detail view: reminder actions gated on actual overdueness)

- The reminders card's creation/snooze/mute controls are disabled (shown,
  not hidden; tooltip + text hint) until the invoice is ACTUALLY overdue:
  past the printed due date, or - without one - past the statutory
  default point (approximated as issue + 30 days, mirroring
  `reminders.recompute_remind_after` and the overdue badge).
- Gated on that business fact, deliberately NOT on `remind_after`:
  snoozes and issued notices push `remind_after` forward while the
  invoice stays overdue, and gating on it would lock out manual
  escalation (1. -> 2. Mahnung) for a week after each notice
  (SNOOZE_AFTER_NOTICE_DAYS = 7).
  History actions (view/download/edit/delete of existing notices) stay
  usable regardless - they manage records, they do not remind anyone.
  Frontend-only: the API keeps accepting notices for any unpaid invoice
  (the frontend is a mirror, not the authority - and authoring a
  reminder early is harmless; it becomes wrong only when SENT, which
  IMS does not do).

## 2026-07-15 (HTML invoice template: html5008, the WeasyPrint reference)

- **First non-LaTeX PDF template**: `html5008`, an HTML/CSS DIN 5008
  letter rendered in-process by WeasyPrint - feature parity with
  gbrief2 (letterhead info column with contact/bank/tax-id, items with
  quantities, per-rate VAT breakdown, all five treatments,
  cancellations, draft watermark, reminders) and the QA reference for
  the HTML render pipeline. Engine choice per the 2026-07-15 evaluation:
  WeasyPrint is the only option satisfying HTML+CSS fidelity, native
  PDF/A-3b (`pdf_variant`) and small-footprint in-process rendering at
  once (Chromium needs a Ghostscript rewrite pass and a browser;
  xhtml2pdf's CSS subset is inadequate).
- **Language-neutral by construction**: every fixed string comes from
  the context's `labels` catalog - so NO `languages` feature bound,
  unlike gbrief2 (class text sets limit it to de/en). Any invoice
  locale renders.
- **Escaping**: the context is escaped with `html.escape` via
  `formatted_context(escape=...)`; the Jinja env (STANDARD delimiters -
  HTML has no collision, the \VAR/\BLOCK forms are LaTeX-specific) runs
  with autoescape OFF, because autoescape on pre-escaped values would
  double-escape. A `nl2br` filter converts prose newlines.
- **Seam parity**: `renderers.html_to_pdf` mirrors `latex_to_pdf` - a
  module-level import in the plugin that tests monkeypatch and the
  conformance suite detects; WeasyPrint imports lazily inside it, as an
  OPTIONAL dependency (`ims[html]` extra; OpenWrt: IMS_RENDERER_HTML) -
  a missing engine raises PluginError at render time, all other
  templates keep working. PDF/A-3b gating (`einvoice and not draft`)
  and the pikepdf XML-embed post-processing are identical to LaTeX.
- **reminder.html is self-contained** (no shared partial with
  template.html), consistent with the same-day decision on the tex
  files: at two document kinds, duplication beats coupling.
- Compile coverage in `tests/test_html_template.py` (real WeasyPrint,
  skips when absent): plain PDF, PDF/A-3b XMP identification, embed
  tolerance, draft gating, reminder letter.

## 2026-07-15 (second HTML template "htmlnova" + HtmlTemplateBase)

- **HtmlTemplateBase (`_html.py`)**: with a second HTML plugin the
  engine mechanics (escaped context without autoescape, nl2br, the
  per-module html_to_pdf seam, PDF/A-3b gating, reminder escaping) are
  extracted into a base, exactly as _latex.py serves the two LaTeX
  plugins. The rule-of-two applies to MACHINERY; the per-document
  template files stay separate per the same-day decision.
- **`htmlnova`**: full gbrief2/html5008 feature set, deliberately
  different design language instead of the inherited correspondence
  look: a document-facts panel (number/date/service period as
  uppercase-caption rows) beside the address window, the total as a
  tinted accent row, ONE accent color (deep petrol #0d5c63, decorative
  only - prints cleanly in grayscale), hairline typography-led item
  table with muted per-cell currency, legal content (reverse-charge
  pair, VAT notice) in left-accent callouts, and the sender's
  contact/bank/tax-id moved into a three-column footer strip repeated
  on every page (where scrlttr2's first-page footer pointed; frees the
  top for the envelope window). Window metrics identical to html5008's
  proven values. Language-neutral (labels catalog only). The service
  period moved from the body area into the facts panel - it remains on
  the document (§ 14 Abs. 4 Nr. 6), just better placed.
- All variants visually verified (multi-rate items, reverse charge,
  cancellation, draft watermark, reminder); compile tests parametrize
  over both HTML plugins.

## 2026-07-15 (nova refinements; service period in the date register)

- `_service_period` exact-date branches now format "d. MMMM y" instead
  of gen1's "dd.MM.y": one document never mixes numeric and word-month
  date formats (date_issued always used the word-month register). This
  is a CONTEXT change, so it applies to every template; the full-month
  ("Juni 2026") and same-day cases were already consistent.
- nova footer: every datum (address, phone, IBAN, ...) is one
  unbreakable line (`white-space: nowrap` items) - a phone number must
  never wrap mid-element; the column captions are bold with a hairline
  underline so they read as headers.
- nova title: the invoice number lives ONLY in the facts panel; the
  title is the document kind alone (cancellations keep the formatted
  reference label - legally load-bearing).

## 2026-07-15 (all printed dates numeric dd.MM.y - REVERSES today's earlier direction)

- Every date printed on documents is now numeric dd.MM.y: date_issued,
  exact service-period dates, the reminder letters' print date. This
  REVERSES the same-day decision that aligned everything on the
  word-month register ("d. MMMM y") - the consistency goal stands,
  the register flipped to numeric. The placeholder dates
  (::invoice_date::, ::date_due::) and the cancellation reference
  already used the locale's numeric medium format, so the whole
  document family is now uniform. Whole-calendar-month service periods
  stay NAMED ("Juni 2026"): that is a period label, not a date.

## 2026-07-15 (draft watermark localized: labels.draft)

- The draft marker was a hardcoded literal "DRAFT" in every template.
  It is now a document-catalog string (`doc_label.draft`: "ENTWURF" de,
  "DRAFT" en) exposed as `labels.draft` in the render context, so it
  follows the INVOICE locale like every other document label - and the
  language-neutral templates (simple_text, html5008, htmlnova) no
  longer carry an English literal that contradicted their neutrality.
  The conformance and compile tests assert the marker via the catalog
  (wording-free convention), not a literal.

## 2026-07-15 (item quantities print bare, no "x" suffix)

- Item lines printed "23x Widget"; the "x" is redundant where column
  captions state the meaning and read as noise. All five templates now
  print the bare locale-formatted count ("23 Widget", "2,5 Stunden");
  the conformance contract (test_items_render_quantities) asserts the
  bare count before the description.

## 2026-07-15 (HTML templates: dedicated right-aligned quantity column)

- html5008 and htmlnova rendered quantities inline in the description
  cell ("23 Widget"), which let description start positions wander with
  the quantity's width. Both now use a dedicated narrow quantity column
  (numbers right-aligned, descriptions flush-left beneath each other);
  the quantity caption gets its own header cell again, and the
  VAT/total rows span accordingly. The conformance contract's
  quantity-before-description check now accepts an HTML column boundary
  alongside inline and the LaTeX "&" forms.

## 2026-07-15 (unit dropdown leaves the invoice form; unit joins the item type)

- The per-item UN/ECE Rec 20 unit select (1756 entries, English-only
  names from the KoSIT source, near-unusable without knowing the code)
  is REMOVED from the invoice form. Units now come exclusively from
  item presets; the model, schema, API and e-invoice pipeline are
  untouched (units still store, copy onto cancellations, serialize, and
  default to C62/"LS" in the XML as before), so the change is a pure
  form simplification and fully reversible.
- Consequence: the unit-code becomes PART of the item type. The
  same-type rule (identical captions per invoice) now also requires an
  identical unit - strict equality, unlike the captions' untyped
  leniency, because units live per item and would genuinely diverge.
  Manually added rows inherit the invoice's unit so homogeneity holds
  by construction. The preset editor gains a visible hint explaining
  the unit field (BT-130, not printed on paper, empty = C62, part of
  the type); the type-rule wording in the ipreset strings names the
  unit.

## 2026-07-16 (amount column captions itself: Summe/Preis by mode)

- The item table's AMOUNT caption is no longer user text. The printed
  column holds line totals in quantity mode and plain prices otherwise,
  so its caption is now the matching catalog label
  (doc_label.column_sum "Summe"/"Total", doc_label.column_price
  "Preis"/"Price"), supplied by the render context - all five templates
  unchanged, they keep reading item_headers.amount. Rationale: the
  free-text caption invited exactly the mislabeling discussed on
  2026-07-15/16 ("Summe" over prices, "Einzelpreis" over sums), and
  every other printed label already comes from the catalog.
- The caption field disappears from the item-preset editor and the
  invoice form. The form's amount-entry column header is now the STATIC
  form-semantic label (Einzelpreis/Betrag + net/gross) - what is typed
  there is always the per-unit price, and the printed caption is no
  longer represented (or misrepresented) in the edit view at all.
- Compatibility: submitted/stored "amount" captions are
  accepted-and-dropped by clean_headers (older clients, stored drafts
  and presets keep working); the type identity and the same-type rule
  now compare quantity+desc captions plus the unit. Starter presets
  ship without amount captions.

## 2026-07-16 (per-year ZIP export from the invoice list)

- GET /api/invoices/archive?year=... streams every issued document of
  one year as a ZIP - one file per invoice, named by its (sanitized)
  number with the extension from its template's output mime (sniffed
  for removed plugins), entry timestamps = issue dates. A ZIP instead
  of multiple downloads: browsers gate multi-file downloads behind
  per-file gestures/popup blockers. Year selection mirrors the list
  endpoint (issue-date year); drafts have no final and never appear;
  an empty year is a 404, not an empty archive. Built in memory - a
  year of one-person-business invoices is a few MB at most.

## 2026-07-16 (navbar "System" link via ims.system_url)

- The navbar (right side, before the user/logout group, set off by the
  usual vertical rule) shows a "System" link when the deployment sets
  `ims.system_url`; absent setting, no button. Deliberately a CONFIG
  key rather than runtime OS detection: IMS is run-method independent,
  and "am I on OpenWrt?" is the deployment's knowledge - the OpenWrt
  package sets `ims.system_url = //luci/` (the scheme-relative form
  follows http/https, matching the host-based nginx routing where LuCI
  answers on the `luci` host). Any other deployment can point it at
  whatever admin UI applies.

## 2026-07-16 (printing: detail button + merged year PDF)

- Detail view: a Print button triggers the embedded viewer's print
  dialog (the blob URL shares the page's origin, so
  contentWindow.print() reaches it); if a browser refuses, the
  document opens in a fresh tab instead.
- Year printing: browsers cannot batch print dialogs, so
  GET /api/invoices/printout?year=... serves ONE pikepdf-merged PDF of
  the year's PDF documents, inline - one document, one dialog. This is
  a PRINT RENDITION, deliberately not the archival documents: merging
  strips PDF/A conformance and e-invoice attachments (the originals in
  the ZIP export keep them), and non-PDF (text-template) documents are
  not part of it. Selection/order mirror the ZIP archive.

## 2026-07-16 (year membership: five OR-criteria, filter dropdown)

- The list view's "year" is no longer only the issue year: an invoice
  belongs to the shown year when it was created, issued, or paid in it,
  when its service period touches it, or when it is STILL OPEN as of it
  (issued in or before the year and not cleared within it - old
  receivables surface in the current view). Criteria are OR-combined
  server-side (`match=` parameter, default all five); a checkbox
  dropdown in the pager row deselects them; deselecting everything
  shows an empty list client-side. Ordering stays by issue date.
- Deliberately NOT changed with it: the prev/next pager anchors on
  issue years, and the ZIP/print exports keep exporting the year's
  ISSUED documents - the filter shapes the view, not the exports
  (a GoBD yearly export must not depend on a UI filter state).

## 2026-07-16 (taxation basis Soll/Ist; year pages follow the business year)

- `users.taxation_basis` ("issued" = Soll, § 16 UStG default; "paid" =
  Ist, § 20 UStG - verified against the statutes: Ist exists ON
  APPLICATION for <= 800k prior-year turnover, no bookkeeping duty, or
  freie Berufe). It models the user's ACTUAL Finanzamt-sanctioned
  status. Effect: which date (issue vs payment) places an invoice in a
  business year for the ZIP/print exports and the revenue summary.
  Deliberately WITHOUT effect on numbering (claimed at issue, always)
  and document content. Frozen while the business year is active (a
  mid-year switch tears the year exports; § 20 permissions take effect
  at year boundaries). Own Alembic revision 7b3a91d20c44, default
  "issued".
- The year-paged views now follow the BUSINESS year (any anchor day),
  not the calendar year: the list's five membership criteria, the
  ZIP/print exports and the monthly revenue stats all evaluate against
  the [anniversary, next anniversary) window; the label year is the
  anniversary's calendar year, exactly as numbering derives its prefix.
  The response carries window_start/window_end; the revenue chart's
  month labels follow the window order (e.g. Apr..Mar). For the default
  Jan-1 anchor nothing changes visibly.
- The list view's membership dropdown keeps its five criteria
  unchanged - the taxation basis shapes EXPORTS and SUMMARIES, while
  the list is a working view where both perspectives (issued/paid)
  remain individually selectable.

## 2026-07-16 (System link: port-pair form follows the browser's host)

- `ims.system_url` gains a second value form: a port pair "8080,8443"
  (http-port, https-port). The link then targets the SAME scheme and
  host the browser reached IMS by, on the mapped port - resolved
  CLIENT-side (app.js), because the server cannot know which name or
  address the client used (IP, hosts alias, DNS name all work). The
  absolute/scheme-relative URL form stays for deployments with a fixed
  admin address. The OpenWrt package switches to "8080,8443", matching
  its LuCI-on-8080/8443 nginx vhost.

## 2026-07-18 (number-generator inversion; start/max are generator-internal)

- **Generators gain `seq_of(number) -> seq`**, the inverse of `gen_nr`
  (`seq_of(gen_nr(seq, ctx)) == seq`). This realizes the position
  recovery ARCHITECTURE.md § Numbering had only assumed ("inverting a
  number-generator plugin"). It recovers the POSITION only; a one-way
  client-derived field in the number (the Fibonacci hash segment) is
  ignored.
- **New `YearPrimeSequence` generator** (`546ce646`): two-digit year -
  the position-th prime, first invoice = 2, no client field. A second
  non-linear demonstration alongside the Fibonacci one, without the
  hashed-name clutter.
- **`start`/`max` are NOT a shared, enforced API.** REVERSAL of a brief
  same-day attempt to hoist them into a base class that hard-capped
  every generator. `start` is generator-internal (only the Fibonacci
  generator reads it, to begin its series at 5); `max` is an
  informational hint of how large the number string grows over a
  business year - nothing enforces it, so generators never hard-stop.
  Consequence, accepted deliberately: the Fibonacci scheme recomputes
  its term from zero each call over exponentially growing integers, so
  per-number cost is ~O(n²) in the year's position (measured: ~7 µs at
  position 1, ~1.2 ms at 10 000). That is a property of a demonstration
  generator, not a limit to police; fast-doubling would fix it if the
  scheme were ever meant for high-volume production use.

## 2026-07-21 (dashboard footer shows the source revision)

- The dashboard gains a footer line "IMS <version> (<revision>)". The
  revision is baked into the wheel at `pip install .` time: setup.py
  (which exists ONLY for this build_py hook - pyproject.toml stays the
  packaging source of truth) writes a generated `ims/_buildinfo.py`
  into the build tree, sourced from `$IMS_SOURCE_REVISION` (tarball
  builds without .git, e.g. distro packaging) or `git rev-parse`.
  Chosen over setuptools-scm (would couple the VERSION to git tags;
  the version is set manually per release) and over reading git at
  runtime only (installed trees are not checkouts). A development
  checkout has no generated file; `ims.buildinfo.revision()` then asks
  git directly, and returns None when nothing is known - the footer
  omits the parenthesis then. The generated file never lands in the
  source tree, so checkouts stay clean.

## 2026-07-21 (internal note editable on every issued invoice)

- The internal note (`invoices.comment`) becomes PATCH-editable on ANY
  issued invoice - regardless of position or business year, and on
  cancellations too - without reissuing. Rationale: immutability
  protects the issued DOCUMENT and its accounting-relevant data; the
  note is IMS-only and never part of the render context, so it belongs
  with the other post-issue mutables (`date_cleared`, `remind_after`),
  all of which share exactly that never-on-the-document property.
  Previously the note froze at issue and could only be changed through
  the last-invoice reissue path. The detail view's note card now always
  shows (a note can be added later, not just changed).

## 2026-07-22 (item quantities: negative allowed, zero refused)

- Quantities may be negative: a deduction line at the regular rate
  (-2 hours x 10.00 prints -20.00 and reduces the totals, VAT
  breakdown included) is an established invoicing idiom for discounts
  and corrections. The schema rule changes from "strictly positive" to
  "not zero" - a zero-quantity line zeroes any price and can only be a
  typo, so it stays refused, now on both sides (the form mirrors the
  rule with a row-scoped error instead of the historical silent 0->1
  coercion). Cancellation math is sign-neutral (it negates unit
  prices, keeping quantities), as is the e-invoice line mapping
  (EN 16931 permits negative line amounts).

## 2026-07-22 (zero quantity allowed: free lines)

- REVERSAL of the same-day "zero refused" rule: a quantity of 0 is a
  legitimate FREE line - it presents an item that normally costs N
  (the unit price stays visible on the document) at a line total of
  0.00. Quantities are therefore unrestricted (0, negative, fractional;
  None still means "no quantity"), and the whole client-side quantity
  guard is gone again. What SURVIVES from the zero-refusal commit is
  its actual point: a typed value stands as typed - the historical
  `|| 1` fallback that silently rewrote 0 into 1 on the issued
  document remains dead; only a BLANKED field counts as 1 mid-edit.

## 2026-07-22 (date_service: one string, not a list)

- The render context's `date_service` becomes ONE pre-joined string
  (contract change): the length-1/2 list shape forced every template
  to carry the same if/else branching - five shipped templates had it,
  which is exactly the boilerplate a convenience value should absorb.
  Formatting rules stay period-label aware: single day -> one date,
  whole calendar month(s) -> named months, NEW whole calendar
  year(s) -> bare year(s) ("2026"), anything else the exact range
  "start - end" (dd.MM.y). Layout freedom to place the two ends
  separately (html_nova's former two-line cell) is deliberately
  traded away for the simpler contract.
- The same string is available in prose as ::service_period:: (all
  placeholder fields, invoice locale, frozen at issue like every
  placeholder); the form and text-preset hints list it.

## 2026-07-22 (prose inline formatting: **bold**, *italic*, ++underline++)

- Prose fields accept a CommonMark INLINE SUBSET, parsed with
  markdown-it-py (the reference CommonMark implementation; new runtime
  dependency) on the "zero" preset - only emphasis, backslash-escapes
  and newlines are live; links, images, code, headings and raw HTML
  never parse. Deliberately existing syntax and existing parser, no
  homegrown mini-language. ++underline++ is the markdown-it
  ecosystem's ins-plugin syntax (underline does not exist in core
  Markdown); mdit-py-plugins does not port that plugin, so
  `_prose.py` carries a faithful ~80-line port of the official rule,
  structurally identical to markdown-it-py's built-in strikethrough.
- Conversion happens at the render seam (`formatted_context`'s new
  `prose` hook), per engine: LaTeX \textbf/\emph/\underline, HTML
  strong/em/u, plain text drops the markers. Text segments still run
  through the engine's escape - the injection contract is untouched.
  Marker-free prose renders BYTE-IDENTICAL to before (pinned by
  tests): existing documents re-render unchanged. Templates print
  prose verbatim, as always; none changed.
- Accepted edge (documented, not worked around): placeholder values
  substituted at issue (::client_name:: ...) are parsed like any
  prose - a client literally named "*stars*" would italicize;
  CommonMark backslash-escapes are the manual out. LaTeX \underline
  does not wrap across lines - acceptable for short emphasis.

## 2026-07-22 (reminder letters format prose too)

- The "reminder letters keep plain prose for now" gap above lasted a
  few hours: the first real reminder showed literal markers. The same
  converter now runs in every engine's render_reminder over the same
  semantic prose subset - salutation, body, valediction, signature;
  `name` and `re_line` are heading lines and stay plain. The reminder
  and reminder-preset hints mention the syntax.
- Same-day follow-up: ::service_period:: substitutes in reminders too
  (their replacement set in services/reminders is separate from the
  issue-time substitution - the second one-sided prose feature within
  a day). CONVENTION going forward: prose capabilities (placeholders,
  formatting) land on BOTH pipelines - invoice prose and reminder
  prose - including the four hint strings and tests on both sides, or
  the divergence is documented here.

## 2026-07-22 (prose formatting: monospace joins)

- Inline code spans (`monospace`, CommonMark backticks - the zero
  preset's own rule, nothing added) join the prose formatting set:
  LaTeX \texttt, HTML <code>, plain text bare. Code content stays
  LITERAL per CommonMark - no nested formatting, no backslash
  escapes - but still runs through the engine escape. Both prose
  pipelines at once (shared converter), all four hint pairs updated.

## 2026-07-22 (placeholder hints: derived, not hand-written)

- The placeholder hint texts were EIGHT hand-maintained strings (4
  keys x 2 languages) with already-drifting wording - the mechanism
  behind "::service_period:: is not mentioned" style gaps. Replaced by
  derivation: the services export PROSE_PLACEHOLDERS /
  REMINDER_PLACEHOLDERS (display order; tests pin them against the
  keys the substitution dicts actually carry), /api/refdata exposes
  them, and one JS builder renders every hint - frame sentence + the
  list (with optional placeholder.<name> annotations from the catalog)
  + the shared formatting sentence (+ the preset pages' fallback
  note). A new placeholder now surfaces in every hint automatically;
  forgetting the constant fails a test. The four view-specific catalog
  keys are gone; en/de key parity is now test-enforced, too.

## 2026-07-22 (outbound e-mail: send invoices over SMTP)

- IMS can e-mail an issued invoice to its client. This is the FIRST and
  only server-side outbound connection, so the offline positioning was
  reframed (README): "offline-capable by default", SMTP an optional
  operator-enabled outbound - parallel to how the browser-side VAT
  check is framed. The old "no e-mail sending" limitation was not a
  principle but the fossil of gen1's INERT e-mail settings section,
  dropped as dead code in gen2 (HISTORY.md); this finishes what gen1
  intended.
- Config is per user (host, port, encryption none/starttls/ssltls,
  username, password, plus a "BCC every send to myself" flag); all
  optional, e-mail is OFF until host+encryption are set. The send path
  keys off the encryption MODE, never the port, so STARTTLS on :25 is
  as valid as :587 - the encryption picker only SUGGESTS a port
  (587/465/25) and never overrides a hand-set one.
- SMTP password stored PLAINTEXT: SMTP AUTH needs the cleartext, so it
  is a recoverable secret by nature. On a single-operator box the DB
  already holds all business data behind the same trust boundary
  (chosen over encrypt-at-rest, which would add a config-secret
  dependency for marginal gain here). It is nonetheless write-only over
  the API - never dumped back; a blank submission keeps the stored one,
  like the login password; `smtp_configured` is the boolean read-back.
- Subject/body: a localized built-in default (::placeholder::-filled)
  the user edits per send, plus an optional PER-CLIENT override
  (clients.email_subject/body). No stored templates, no preset surface
  (considered and declined - one body per client covers a one-person
  tool; per-send editing absorbs ad-hoc variation). The default's
  language is the USER's own invoice locale with the standard
  full-locale -> language -> English fallback: deliberately NO
  country->language table and NO client-locale field are maintained
  (both considered and dropped) - a client who needs another language
  gets a per-client override.
- Recipient defaults to the client's address, is editable, and has a
  one-click "to me" to send a reference copy to the user instead.
  Attachments: always the document PDF; for e-invoices additionally the
  bare XRechnung XML (some B2G recipients want it separately; the
  hybrid PDF already embeds it). All columns are nullable -> the
  migration (b2e4a7c1d3f5) is data-preserving and e-mail stays off for
  existing users.

## 2026-12-03 (LaTeX: babel `german` replaces `ngerman`; TeX Live 2026.11 minimum)

- REVERSAL of the documented "keep `ngerman` until pre-3.0 TeX Live is
  out of support" rule. TeX Live 2026.11 (babel 26.16) rejects `ngerman`
  under the ini mechanism that both LaTeX templates use (`provide=*`),
  so every German LaTeX document failed to compile - invoices,
  cancellations and reminders alike. Under ini, `german` selects
  babel-de.ini with the reformed (1996) hyphenation (verified on the dev
  host). Older TeX Live is deliberately no longer supported (user
  decision): there `german` may mean the 1901 orthography. The vendored
  g-brief2.cls default (`\sprache`) follows. Lesson recorded: legally
  binding output depends on the host toolchain; the real-compile tests
  in test_latex_template.py are what caught it after the distro update.

## 2026-12-03 (drafts: the issue date is chosen at issue time)

- A draft no longer stores an issue date, and issuing a draft never
  uses one stored on the row: the issue request's `date_issued` applies
  (the form sends its date field, which stays freely selectable within
  the pipeline's bounds), else today. Changed from: issue_draft fell back
  to the row's date_issued, which the form always filled with the day
  the draft was last saved - so an invoice issued from an older draft
  was silently backdated. Drafts saved before this change keep their
  stored value, but it is ignored on issue.

## 2026-12-03 (prose prefill: ask only when a default changed)

- The "replace edited fields?" question is asked only
  when a field's computed DEFAULT changed since the previous pass (and
  the field holds hand-edited text). Changed from: comparing the edited
  text against the new default, which flagged every edited field on
  every recompute trigger and re-asked after "keep mine".

## 2026-12-03 (static assets: cache key includes the build revision)

- The cache-busting query token is `<version>-<revision>` (the revision
  baked into the wheel, see buildinfo), version only when no revision is
  known. Changed from: version only - deploys without a version bump
  served fresh templates with day-old cached app.js until a hard reload
  (e.g. the July "card shows, Edit button missing" incident).

## 2026-12-03 (VAT ids stored canonical)

- `users.vat_id` and `clients.vat_id` are canonicalized on load
  (separators dropped, upper-cased) and existing rows were migrated
  (c4f8d2a61e93). Chosen over normalizing only for the BZSt request:
  the stored id is also what documents print and the e-invoice XML
  carries, so it must not depend on how it was typed. Consequence: an
  id typed with separators prints without them (`CHE-123.456.789 MWST`
  -> `CHE123456789MWST`). Re-entering the same id in another format is
  not an edit and keeps a stored verification. Steuernummer and KU-IdNr
  are untouched (their separators are part of the format).

## 2026-12-03 (eVatR: only verdicts are archived; "verified" means confirmed)

- REVERSAL of "HTTP error bodies carry an evatr-* status and count as
  responses": every eVatR answer used to be archived on the client, so a
  malformed query, a problem with the user's OWN id, the session quota
  or a BZSt outage was recorded as "failed" - i.e. as if the authority
  had called the client's id invalid, in the § 18e documentation. Now
  answers are classified by evatr code (per the API spec; HTTP status
  is unusable - "not issued" arrives as 404): only verdicts are
  archived, everything else is reported and leaves a stored verdict
  alone.
- "verified" now requires every compared detail confirmed (all A).
  Changed from "no B": all-D (member state disclosed nothing) or C (not
  requested) counted as verified, overstating what was confirmed; that
  is now the separate state "valid, details not confirmed". The badge
  for "failed" reads "VAT ID not valid" (it only means that now).
- Already archived results are not re-evaluated.

## 2026-12-03 (Swiss VAT numbers: checked against the UID register)

- CHE ids are verified against the Swiss federal UID register
  (`ValidateVatNumber`, SOAP, CORS-open), routed by prefix: EU ids except
  DE -> BZSt eVatR, CHE -> UID register, others -> no check. VIES was
  considered and rejected: it covers no non-EU ids, and for EU ids it
  only repeats a plain validity check eVatR already gives in its
  stronger, qualified form. Like eVatR the call is made by the browser
  (the server stays offline). The register compares no name/address, so
  a Swiss result is at best "valid", never "verified".

## 2026-12-03 (default reminder text: no claim of default/Verzug)

- The German default reminder body said the payment "wurde zum
  ::date_due:: fällig und ist damit in Verzug". Changed to "war zum
  ::date_due:: fällig": a printed due date does not by itself put the
  client in default. § 286 Abs. 2 Nr. 1 BGB needs a time "nach dem
  Kalender bestimmt" (as commonly read, an agreed one, not one the
  invoice sets unilaterally - not verified against case law); otherwise default starts with a Mahnung (Abs. 1) or 30
  days after due date and receipt of the invoice (Abs. 3) - for
  consumers only if the invoice pointed that out. The reminder states
  the undisputed fact (due date passed) and leaves the legal
  consequence out.

## 2026-12-04 (reminders without a due date; empty placeholders flagged)

- The built-in reminder body names the due date ("Die Zahlung war zum
  ::date_due:: fällig"); on an invoice without one it printed
  "zum **** fällig" (bold markers around the empty placeholder). A
  second default, `reminder_body_no_due`, is used instead - same split
  as `payment_terms` / `payment_terms_no_due`, chosen by the invoice's
  due date in the composer prefill and in the server's fallback for an
  unset body. It states "Die Rechnung vom ::invoice_date:: ist seitdem
  offen" (en: "It has been outstanding since ::invoice_date::").
  Rejected: printing the invoice date as the due date (legally due
  immediately, § 271 Abs. 1 BGB, but reads as a reprimand), issue + 30
  (a due date nobody agreed to), and a day count (needs a new
  placeholder; the date says the same).
- The English reminder default gained the due-date sentence, so both
  languages carry the same information: "Payment was due on
  ::date_due::." ("is still outstanding" became "has not been paid
  yet" to avoid saying "outstanding" twice in the no-due variant).
- Own texts are not rewritten: the invoice form and the reminder
  composer show an advisory notice when a printing field uses a
  placeholder this document has no value for - ::date_due:: without a
  due date, ::amount_desc:: on itemised invoices or without a line
  name. Not blocking: whether a gap in a sentence matters is the
  author's call. Considered and rejected: optional-segment syntax in
  prose (new syntax for one sentence) and silently dropping sentences
  with empty placeholders (implicit deletion of authored text). The
  placeholder hint lists ::date_due:: as "empty without a due date".
- The text-preset editor shows the due-date variant as the reminder
  body's baseline; it has no invoice to decide by.

## 2026-12-04 (e-invoice references per invoice: BT-10 and BT-13)

- The buyer reference / Leitweg-ID (BT-10) becomes an invoice property
  (`invoices.buyer_reference`). It was read from the client at issue
  time and afterwards existed only inside the stored XML: not visible,
  not searchable, and a re-issue picked up the client's CURRENT value.
  By EN 16931 it is a field of the individual invoice; a public
  authority may run several Leitweg-IDs (one per receiving office) and
  businesses may assign one per order.
- REVERSAL (partial) of 2026-07-13 "client saves refuse missing fields
  while the toggle is on": the client's buyer reference is now only a
  DEFAULT and optional; the requirement moves to the invoice (checked
  at issue, keyed to the invoice field). The client e-mail (BT-49)
  stays required on client save.
- Form: the field is prefilled with the client's default and editable;
  a client switch REPLACES it without asking (unlike prose - a
  reference typed for one client is practically never right for
  another, and portals reject a wrong Leitweg-ID). A value equal to the
  client's default is stored as NULL on drafts = inherit: drafts and
  periodic templates follow a later change of the default.
- Cancellations default to the ORIGINAL's references (the office that
  booked the original must book the cancellation) and may override
  them in the cancellation form - e.g. a cancellation requested at the
  correcting office after a wrong Leitweg-ID. The XML's preceding
  invoice reference (BG-3) links the two either way.
- New: the buyer's order number (BT-13, purchase order reference,
  `invoices.order_reference`), per invoice only, no client default;
  copies of an invoice do not inherit it (a copy is a new order).
- Both fields are shown only while e-invoicing is on, are XML-only (no
  template prints them; printing would need localized labels) and are
  not stored on invoices issued without e-invoicing - like the XML.
- Migration e7a1c3b5d9f2 backfills issued e-invoices from their stored
  XML (the value actually sent), not from the client's current value.

## 2026-12-04 (e-invoice references as placeholders)

- `::buyer_reference::` and `::order_reference::` are placeholders in
  invoice prose, reminder prose (the chased invoice's frozen values)
  and, via the invoice set, e-mail texts - the fields themselves stay
  unprinted, a text may quote them. issue() now resolves the
  references BEFORE substituting, so an inherited client default
  substitutes and a plain invoice substitutes nothing (it stores no
  references). The empty-placeholder notices cover both.

## 2026-12-05 (drafts: keep when issuing, save as new)

- From an open draft, both action buttons become split buttons: the
  button keeps its default (save the draft's changes / convert the
  draft into the invoice), the arrow offers the alternative (save as a
  NEW draft / issue and KEEP the draft). No question dialog (user
  preference: no modals for the routine choice).
- "Issue, keep draft" issues the form's content as a new invoice
  through the regular direct-issue path; the draft stays AS STORED -
  unsaved form edits go into the invoice only (user decision).
- Changed from "a periodic's template cannot be issued manually": the
  keep-draft issue is allowed for it after a warning that an extra
  invoice can overlap the periodic's billing cycle; that warning
  replaces the plain issue confirmation. The main (converting) button
  stays disabled - converting would consume the template. "Save as new
  draft" from a template creates an ordinary draft and skips the
  "changes all future invoices" warning (the template is untouched).

## 2026-12-05 (EN 16931 codes in the invoice form)

- With e-invoicing on, the invoice form shows the EN 16931 business-term
  code next to every field the XML is built from (services/einvoice.py
  is the reference for the mapping): buyer BG-7, issue date BT-2, due
  date BT-9, service period BT-73/BT-74, buyer reference BT-10, order
  number BT-13, payment terms BT-20, VAT treatment BT-118/BT-151/BT-120,
  item quantity BT-129, name BT-153, net price BT-146, line total
  BT-131, VAT rate BT-152 (the one-sum fields alike), totals
  BT-109/BT-110/BT-112. The codes are what portals, validators and
  public-sector buyers name in their error reports and requirements.
- Prose fields (salutation, body, footer, valediction, signature) carry
  no code: IMS does not put them into the XML. The amount fields keep
  their code in gross-entry mode too - the XML receives the net value
  computed from them.
- In the item table the codes sit in a second header row: next to the
  editable column captions they would squeeze the inputs.

## 2026-12-05 ("edit as new" copies the order number)

- Changed from 2026-12-04 ("copies of an invoice do not inherit it - a
  copy is a new order"): "edit as new" takes the order number (BT-13)
  over like every other field. No field gets special treatment on a
  copy (user decision); framework orders span many invoices, and the
  field is visible and editable while e-invoicing is on. Cancellations
  and periodic invoices carried it over already.

## 2026-12-05 (save an issued invoice under edit as a new draft)

- Editing an issued invoice (edit-last) now offers "save as new draft":
  the form's content becomes a separate draft; the issued invoice is
  not changed (number, content, issued state) - only re-issuing
  replaces it. Previously the draft button was hidden in edit mode.
  Cancellations keep no draft option (a cancellation exists only as
  the issued document referencing its original).
- The draft carries the form's content as loaded: the issued prose
  with its placeholders already substituted, like "edit as new" -
  re-inserting placeholders is up to the user. The issued due date
  does not go stale in it: opening a draft re-derives the due date
  from the profile and the issue date.

## 2026-12-05 (drafts: the due date is decided afresh)

- Opening a draft does NOT restore its stored due date or its due-date
  on/off: the checkbox follows the profile default and the date is the
  issue date (today) plus the payment days - exactly like a fresh
  invoice. A draft is issued later than it was saved, so a stored due
  date would be stale. User decision; documented so the lost "no due
  date" choice is not mistaken for a bug.
- Fixed alongside: with the profile default off, re-ticking the
  checkbox brought back the draft's stored date (the loader still
  copied it into the field); it now computes the fresh date as well.
  Removed the draft loader's dead `dueEnabled = !!src.date_due`, which
  the prefill always overwrote and which suggested the opposite intent.
  Edit-last is unaffected: it keeps the ISSUED due-date decision.

## 2026-12-05 (EN 16931 codes: tooltips instead of badges)

- Changed from the badges of the same day ("EN 16931 codes in the
  invoice form"): the visible code badges cluttered the form (user
  feedback). The codes now live only in the tooltips of the field
  labels, column headings and total lines - "E-Rechnung (EN 16931):
  BT-2" - and only while e-invoicing is on. An existing tooltip (due
  date) keeps its text and gets the code as a second line. The mapping
  is unchanged; the extra header row in the item table is gone.

## 2026-12-05 (Nova: service period wraps, captions on the baseline)

- Nova's facts panel kept every value on one line; month-name periods
  ("September 2026 - Dezember 2026") and exact ranges were wider than
  the space beside the caption and ran over it. The service period now
  wraps - ONLY between "from" and "to" (user decision; every other
  space is a no-break space, so month names, years and dates never
  split). Number and date stay single-line.
- Caption and value are aligned on their text baseline; top alignment
  left the smaller caption visibly higher.
- Pinned by a layout test on WeasyPrint's real box geometry (no
  overlap, shared baseline, the expected line split).

## 2026-12-05 (buyer reference: "-" when the client has no default)

- With e-invoicing on, the invoice form prefills the buyer reference
  with "-" when the client has no default (initial load and client
  switch; a client default still wins). User decision. Basis: XRechnung
  BR-DE-15 only demands a non-empty BT-10; the KoSIT FAQ says B2B needs
  no Leitweg-ID; the BMF letter of 15.10.2025 (Rn. 6b, 35a) calls a
  missing BT-10 a business-rule error without VAT consequence. No
  official placeholder value exists - "-" is a convention.
- The "-" is a visible, editable value and is sent like a typed one
  (a draft saved with it keeps it). The server is unchanged: the API
  still refuses an e-invoice with an empty buyer reference. Public
  bodies need a real Leitweg-ID - their portals reject "-".

## 2026-12-05 (e-invoice XML: prose without formatting)

- BT-20 (payment terms) - the only prose field in the XML - carries the
  text WITHOUT its inline formatting markers (**bold**, *italic*,
  ++underline++, `mono`), converted exactly like the plain-text
  template does (backslash-escapes resolve). The PDF shows the
  formatting, the XML the same words. Before, the markers went into the
  XML literally. User decision.
- Item names / the one-sum line name (BT-153) stay verbatim: no
  template formats them, so the PDF prints them literally too -
  stripping them would make XML and PDF diverge (BMF 15.10.2025: the
  structured part is authoritative, the image part should match).
- No template markup can reach the XML by construction: it is built
  from the stored values and the plain catalog notices, never from
  template output, and XML-escaped. Pinned by a test issuing through
  both LaTeX and both HTML templates.

## 2026-12-05 (prose: two font sizes and centered lines)

- Prose fields (invoice and reminder alike) gain three marks: slightly
  larger and slightly smaller text, and centered lines. User request;
  syntax chosen by the user from three proposals.
- No CommonMark syntax exists for either, so the marks follow
  established extensions: Pandoc's bracketed spans restricted to two
  classes, `[text]{.large}` / `[text]{.small}`, and the
  markdown-it-center-text arrows `->text<-`. Anything else stays text:
  other classes, a bare `[x]`, an arrow that does not open AND close a
  line ("A -> B"), arrows around several lines, arrows inside a size
  span. The marks nest with the existing ones.
- Sizes: LaTeX `\large`/`\small` (12pt/10pt at the templates' 11pt,
  +9.6 %/-8.7 %); HTML uses the matching 1.1em/0.9em so both engines
  look alike.
- Centering is a whole-line property. It renders as a full-width box
  inside the running text, not as a paragraph: the line sits between
  its neighbours with normal line spacing, and the LaTeX markup holds
  no `\par`, which would be an error in g-brief2's non-`\long` letter
  macros (`\Anrede`, `\Gruss`, `\Unterschrift`). Glue after the LaTeX
  box absorbs scrlttr2's 1em `\parfillskip` (parskip=half) when the
  line ends a field. The box centers within the width the template
  gives the field - g-brief2's closing sits in a 3.5in box and centers
  there; scrlttr2's `\closing` measures the closing, so a centered
  closing (and the signature under it) spans the text width. Accepted:
  KOMA itself then logs a 1em overfull box (its own paragraph ends
  after its group restored the 1em `\parfillskip`); the overflow is
  that empty glue, nothing prints past the margin.
- Plain-text output (the text template, the e-invoice XML BT-20)
  drops the marks like all others.

## 2026-12-05 (e-mail: choose the e-invoice attachments)

- The e-mail dialog offers e-invoices the same parts as the download
  menu, as two independent checkboxes: hybrid PDF and XRechnung XML,
  both ticked by default (the previous fixed behaviour). User decision,
  chosen over a PDF/XML/both selector and over the download menu's
  either-or. Sending needs at least one part - an e-mail without the
  invoice is refused (Send disabled in the dialog, 422 from the API).
- Plain invoices have one document and show no choice.
- API: POST /api/invoices/{id}/email takes `attachments`, a non-empty
  list from "document" (the issued document; for e-invoices the hybrid
  PDF) and "xml". Absent means everything the invoice has, so existing
  callers keep their behaviour; asking a plain invoice for "xml" is a
  422, not silently dropped.

## 2026-12-05 (e-mail attachments: tooltips with the requirements each part meets)

- The attachment checkboxes carry tooltips naming the standard each
  part follows and where it is accepted; the group label notes that
  both together are copies of one invoice. User request. Content and
  sources: VAT.md section 7b (verified the same day against § 14 UStG,
  the BMF letters of 15.10.2025 and 15.10.2026, §§ 4-5 ERechV and the
  OZG-RE pages).
- Notable result: the default (both parts) suits B2B, but the federal
  platform OZG-RE rejects such an e-mail - it takes ZUGFeRD XRECHNUNG
  only as bare XML and refuses any further attachment. The tooltip
  states this; the default stays "both" (B2B is the main use) and the
  dialog does not guess whether a recipient is an authority.
- Native `title` tooltips, as in the invoice form. The versions named
  are those the code produces; a test ties the XRechnung version to
  `einvoice.GUIDELINE_URN`.

## 2026-12-06 (README: two limitations dropped)

- The Limitations section no longer lists "E-invoices are B2B-oriented"
  and "E-mail is send-only and manual". User decision. No behaviour
  changed: IMS still issues and sends only - it does not receive or
  parse inbound e-invoices or mail, has no scheduled dispatch and no
  portal workflows. The B2G scope is recorded under 2026-07-13
  (e-invoices), the federal portal's e-mail rules in VAT.md section 7b.

## 2026-12-06 (README: the offline note leads the feature list)

- "Offline-capable by default" moves from the end of the feature list
  to its first position, and the intro states it in one sentence. User
  request: the property was understated for what sets IMS apart.
- The offline facts previously spread over the intro, the e-mail, the
  VAT-ID and the "self-contained" bullets (vendored assets, local
  rendering, mirrored reference data, browser-side register queries,
  SMTP as the only server-side outbound) are stated once, there. The
  framing of 2026-07-22 is unchanged: "by default", with SMTP as the
  optional, operator-enabled exception.
- "Self-contained and small" becomes "Small footprint" (what remains of
  it); the e-mail bullet moves behind the e-invoice and template
  bullets it refers to.

## 2026-12-06 (README: disclaimer; no references to the old version)

- The README opens with the description, followed by a disclaimer: large
  parts of the project are LLM-generated, and how it came about. User's
  text and decision.
- The README no longer mentions the first version, its `master` branch
  or HISTORY.md: only the current branch is to be published (probably
  as `master`). Other files still refer to gen1/gen2 and HISTORY.md;
  whether they change is open.
- Target audience widened from "one-person businesses" to "small
  businesses" (user decision).

## 2026-12-06 (README: semantic line breaks)

- README.md uses semantic line breaks instead of hard wrapping at 72
  columns: a new line at each sentence, long sentences also at clause
  boundaries (semicolons, colons, parentheses, dash-set asides). User
  request: the README is meant to be edited by hand, and an edit should
  touch only its own lines instead of re-flowing a paragraph.
- Rules that keep the rendering stable: a line never starts with a
  dash-space (Markdown would read a list item - the old reminders
  bullet had that bug), and no trailing spaces (hard break).
- The other .md files keep the 72-column wrap for now.

## 2026-12-06 (HISTORY.md removed)

- HISTORY.md - the review of the first version, what the rewrite
  changed, and the dependency baseline of 2026-07-04 - is no longer
  part of the repository. User decision: fewer documents, and only the
  current branch is to be published.
- Earlier entries in this log that point to HISTORY.md refer to that
  removed file. ARCHITECTURE.md, CLAUDE.md and DEVELOPMENT.md no longer
  list it.

## 2026-12-06 (license: MIT)

- IMS is published under the MIT license (user decision): LICENSE in
  the repository root, `license = "MIT"` in pyproject.toml, a License
  section in the README. Copyright years 2015-2026: the first version's
  commits start in 2015, and the current code ports parts of it.
- The license covers IMS's own code. Vendored third-party files keep
  theirs: Bootstrap, Alpine.js and Chart.js (MIT), the g-brief2 LaTeX
  class (LPPL 1.1 or later) and the reference data (per file in
  src/ims/data/SOURCES.md).

## 2026-12-06 (g-brief2.cls: marked as a modified version)

- The vendored g-brief2.cls is a modified copy of an LPPL-licensed
  class and now says so, as LPPL 1.3c clause 6 requires for a modified
  file (read from the license text): a prominent notice in the header
  listing the changes, a statement that the original's author does not
  support this version, where to get the unmodified package (CTAN),
  and "modified for IMS" in the `\ProvidesClass` banner the class
  prints when loaded.
- The file keeps its name, so the templates' `\documentclass{g-brief2}`
  is unchanged.
