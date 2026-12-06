# Development handbook

How this project is worked on: conventions, hard-won pitfalls, and the
agreed open items. Written so a human or an LLM can pick up the project
cold and continue with the same priorities.

## Document map: what goes where

Three rules apply to every file below:

1. **One home per fact.** A statement lives in the file that owns its
   subject; other files link to it instead of repeating it.
2. **Reference files describe the current state.** README.md,
   ARCHITECTURE.md, TEMPLATES.md and VAT.md say how things ARE. How
   they came to be is DECISIONS.md's subject; what was broken and how
   it was fixed is told in the commit message and nowhere else.
3. **The owning file changes in the same commit** as the code it
   describes.

| File | Owns | Does not hold |
|---|---|---|
| README.md | What IMS is and does, for someone deciding to use or install it: description, features, product limitations, screenshots, setup, production notes. Features and Limitations are updated whenever a feature lands, a limitation appears or one is lifted | design rationale, contributor process |
| ARCHITECTURE.md | How IMS is built: invariants (ownership, numbering), domain semantics (invoice lifecycle, reminders, e-mail, e-invoices), business-year arithmetic, locale handling, the API surface, technical limitations | tax law (VAT.md), the template contract (TEMPLATES.md) |
| TEMPLATES.md | The contract for authors of invoice templates and number generators: registries, the `features` schema, the render context, string ownership, the built-in inventory, the authoring checklist | what a document must state by law (VAT.md § 6) |
| VAT.md | **Single point of truth** for tax and e-invoice law and how IMS maps it: statutes (linked, with verification dates), treatments, identifiers, enforcement of the VAT rules, print obligations, e-invoice category mapping and delivery rules. Law > VAT.md > code | mechanics that are not legal requirements (ARCHITECTURE.md) |
| DECISIONS.md | Dated design decisions and reversals, each with its reason and, where one exists, a revisit trigger | bug fixes; descriptions of the current state |
| DEVELOPMENT.md | This file: how the project is worked on - conventions, the pitfall catalog, open items | |
| src/ims/data/SOURCES.md | Provenance, license and refresh procedure of the vendored reference data and frontend libraries | |
| CLAUDE.md | Entry point for assistant sessions; it only loads this file | rules of its own |

Limitations come in three kinds, each with one home: what a user
cannot do with IMS is a **product limitation** (README.md); what the
implementation constrains for whoever runs it is a **technical
limitation** (ARCHITECTURE.md, "Known limitations"); work that is
planned or agreed is an **open item** (below).

## Mindset and priorities (in order)

1. **Accounting integrity beats everything.** No duplicate invoice
   numbers, no gaps, no silently incomplete documents. Anything that
   could corrupt the books fails loudly (422/412/409) *before* a
   sequence number is claimed. When in doubt, refuse to issue.
2. **The law is verified, not remembered.** Legal claims cite fetched
   primary sources (gesetze-im-internet.de, EUR-Lex) with links and a
   verification date. Product simplifications that go beyond the law are
   explicitly labeled as design decisions (see VAT.md § 2.2) with their
   revisit triggers.
3. **The server is the authority; the frontend is a mirror.** Every rule
   shown in the UI is re-enforced in `services/issuing.py` or the
   schemas. UI conveniences (filters, disabled controls, warnings) never
   substitute for validation.
4. **Minimal, well-maintained dependencies**; versions checked against
   the registries and audited (`pip-audit`) before adoption; frontend
   libraries vendored and integrity-verified, no CDN at runtime, no
   build step.
5. **Consistency over islands.** One template engine, one locale
   vocabulary, and a UI that is localized wholesale or not at all
   (English and German today - see ARCHITECTURE.md "UI language").

## Process conventions

- **Commit messages tell the story**: what, why, and - where behaviour
  deviates from an earlier decision - an explicit "changed from ..."
  explanation. Design decisions additionally get an entry in
  DECISIONS.md, because the history may be squashed before a release;
  a bug fix is explained in its commit message only.
- **Docs travel in the same commit** as the change they describe
  (VAT.md especially - its own rule), in the file the document map
  names as the owner. Pitfall, hit twice: scripted doc
  patches (`python - <<EOF ... assert old in s`) fail silently on stale
  anchors while the surrounding shell keeps going and the commit
  proceeds without the doc. Either chain with `&&` across the heredoc,
  or verify the patch applied before committing; if it slipped, amend
  (`git commit --amend`) rather than stacking a fix-up.
- **Migrations (since v0.1.0)**: every schema change ships its own
  Alembic revision with a data-preserving upgrade path, committed
  together with the model change; upgrade an existing database with
  `alembic -c <ini> upgrade head` (ims-initialize-db does the same).
  Revision 1652e6cb0742 ("v0.1.0 initial schema") is the frozen baseline
  and the earliest supported schema - never regenerate it. v0.1.0 is the
  first release; the pre-release 0.0.1a dev-era migrations were collapsed
  into this single baseline and there is NO upgrade path from before it
  (0.0.1a never shipped to any device - all installations were dev/wiped).
- **E-invoice maintenance duties**: (1) the XRechnung guideline URN in
  `services/einvoice.py` is version-pinned (KoSIT revises the standard
  on a schedule and validators retire old versions - bump and re-run
  acceptance); (2) full conformance is a MANUAL acceptance step, the
  suite pins structure only: run the KoSIT validator
  (github.com/itplr-kosit/validator, Java) against the XML and veraPDF
  against the hybrid whenever the XML builder, the embed step or a
  template's PDF/A setup (LaTeX pdfx, WeasyPrint `pdf_variant`)
  change; (3) the e-mail dialog's attachment
  tooltips name the ZUGFeRD/XRechnung versions and the federal
  portal's (OZG-RE) acceptance rules - re-check them against VAT.md
  section 7b on a version bump or when the BMF/OZG-RE rules change
  (a test pins only the XRechnung version).
- **Vendored reference data** (src/ims/data/): verbatim copies of
  public datasets (countries/currencies, VAT rates, UN/ECE Rec 20
  units). Provenance, licenses and the refresh procedure per file:
  src/ims/data/SOURCES.md. Refreshes are diffed like dependency bumps
  (supply-chain rule); no runtime network access.
- **Formatting**: README.md uses semantic line breaks - a new line at
  each sentence, long sentences also at clause boundaries - so that an
  edit touches only its own lines. A line never starts with a
  dash-space (Markdown would read a list item) and never ends in
  spaces (hard break). The other documents wrap at 72 columns.
- **Screenshots** live in docs/screenshots/ and are regenerated from
  seeded demo data with docs/screenshots/generate.py when views change
  materially.
- **Tests before commit** (`.venv/bin/python -m pytest`), and every
  found bug gets a pinning test.
  Assertions go against *rendered documents* (decoded base64 output)
  where the contract is the document, not just the model.
- **Wording-free assertions**: catalog strings are product wording and
  change freely - tests assert them via `document_string()` /
  `prose_defaults()` lookups (content requirements are then pinned on
  the CATALOG value, e.g. `"§ 19" in notice`), or semantically via API
  fields. Hardcoded literals are reserved for legally PRESCRIBED text
  (the § 14a Abs. 5 reverse-charge notice - deliberately a literal so a
  catalog rewording fails the suite) and template-identity strings
  (e.g. g-brief's own fixed wording).
- **Verification style**: prefer in-process WebTest
  (`TestApp(get_app("development.ini"))`) over background `pserve` +
  curl for smoke checks - the harness reaps background processes and
  stray servers on port 6543 have produced misleading results twice.
- **Browser tests** (tests/test_browser.py) drive the DISTRO chromium
  through the DISTRO chromedriver (apt-signed; the pip selenium package
  is only the client, and the explicit driver path keeps
  selenium-manager from downloading binaries). They need a
  once-initialized browser profile in tests/chrome-profile-template/
  (gitignored, machine-generated; recipe and background in the module
  docstring) or one named by IMS_CHROME_PROFILE_TEMPLATE;
  IMS_WEBDRIVER_URL connects to an external driver instead. Without
  these the browser tests skip. Extend them whenever frontend logic
  changes; the net/gross entry-mode conversion is not covered yet.

## Pitfall catalog (things that already bit once)

Documented in ARCHITECTURE.md where architectural; listed here so nobody
re-learns them:

- **marshmallow 4**: validators returning `False` are silently ignored -
  they must raise `ValidationError` (`schemas/validators.py::member_of`).
  Schemas validate dicts; views copy explicit `*_WRITABLE` allow-lists
  onto entities - never build ORM objects in schemas.
- **Jinja2 on dicts**: attribute lookup beats item lookup, so a dict key
  named `items` resolves to `dict.items` - render context uses
  `line_items`/`lines`.
- **dateutil year arithmetic**: `Feb 29 + 1 year` clamps to Feb 28; a
  window computed from a clamped date drifts when the leap day returns.
  All business-year boundaries derive from the anchor via
  `date.replace(year=...)`; Feb 29 anchors are rejected at input.
- **JS dates**: `new Date("YYYY-MM-DD")` parses as UTC midnight and
  displays the previous day west of Greenwich - date-only values are
  parsed as local (`fmtDate`), calendar math uses UTC accessors
  (`isoAddDays`/`isoDayBefore`). `money()` guards `toLocaleString` with
  try/catch; `fmtDate` does not yet (known small gap).
- **Alpine radios**: `x-model` compares string values, so boolean state
  never initializes the checked attribute - use `:checked` + `@change`
  (net/gross radios).
- **Alpine `$refs` vs `x-if`**: elements inside `<template x-if>` are
  rendered AFTER the current tick, so setting state and immediately
  touching a `$ref` inside that block throws on `undefined` - `await
  this.$nextTick()` first (invoice detail iframe). Related: a broad
  `catch` around init must not funnel plain JS exceptions into
  `parseError()`, which labels anything without `.status` as "Network
  error" while devtools show no failed request at all.
- **Gross/net asymmetry**: removing VAT is division by `(1 + r/100)`,
  never multiplication by `(1 - r/100)`. The backend never derives net
  from gross; gross is derived *additively* (net + quantized VAT) so the
  printed triple always sums. Typed amounts are *converted* when the
  entry mode flips - reinterpreting the digits would change what the
  client is charged.
- **SQLAlchemy ORM UPDATE in tests**: `Session.execute(update(...))`
  synchronizes in-memory objects, which can hide the staleness a
  race-condition test is trying to create - simulate concurrent writers
  with a separate engine/connection.
- **Raw SQL through the test `db` fixture is silently rolled back**:
  zope.sqlalchemy commits a session only when it was marked dirty, and
  only ORM flushes mark it - a bare `session.execute(text("UPDATE ..."))`
  runs, reads back its own changes inside the transaction, then vanishes
  at commit with no error. Call `zope.sqlalchemy.mark_changed(session)`
  first (or mutate via ORM objects). Cost a debugging round while
  seeding screenshot scenarios: backdates "applied" but never landed.
- **SQLite `ALTER TABLE RENAME` rewrites inbound foreign keys**: since
  SQLite 3.25 `RENAME TABLE invoices TO invoices_old` also rewrites the
  FK definitions in OTHER tables (`invoice_items`, `periodics`) to point
  at the new name. The draft-feature rebuild (rename -> create fresh
  `invoices` -> drop `invoices_old`) thus left those FKs dangling at a
  vanished table; issuing an invoice with items then 500'd on the item
  INSERT (`no such table: invoices_old`), and it stayed silent until a
  real issue because the test suite uses `create_all` (no rebuild path).
  Fix for any live-DB table rebuild: wrap it in `PRAGMA
  legacy_alter_table=ON` + `PRAGMA foreign_keys=OFF` (SQLite's
  documented 12-step alter), which keeps the final rename from touching
  other tables' schemas; afterwards `PRAGMA foreign_key_check` must be
  empty. Better yet, prefer additive `ADD COLUMN` and avoid rebuilds.
- **SQLite concurrency**: serialization comes from the counter-row
  UPDATE (write lock) + `busy_timeout` pragma; correctness does not
  depend on SQLite's global write lock (the code is Postgres-ready).
- **Bootstrap display utilities beat Alpine's x-show**: `.d-flex` (and
  friends) are `display: ... !important`, so `x-show`'s inline
  `display: none` loses and the element stays visible. Bind the class
  instead: `:class="cond ? 'd-flex' : 'd-none'"`. Found twice (invoice
  detail reminder actions, invoice list pagination).
- **Native date inputs hide impossible dates**: typing "31.09.2026"
  leaves `value === ""` with `validity.badInput` set - x-model only ever
  sees the empty string, which the draft payload read as "unset" and
  dropped silently. Check `badInput` before building any request
  (`invoiceFormPage._datesValid`); the server never sees the bad value.
- **LaTeX packages lie about their age**: `draftwatermark` breaks inside
  the g-brief classes' output routine (unbalanced colour group at
  shipout: "Extra }" / keyval errors) - the draft watermark is drawn
  with `eso-pic` + `graphicx` + `xcolor` instead. And a minimal TeX Live
  lacks the legacy babel language files, so both LaTeX templates load
  babel with `provide=*` (babel's bundled locale data). The German
  hyphenation patterns still come from `texlive-lang-german`; without
  it documents compile, but German text is not hyphenated by German
  rules. Tests that monkeypatch `latex_to_pdf` cannot see such
  failures; `test_latex_template.py` really compiles every
  template x language x draft combination (skips without a toolchain).
- **babel `german`, not `ngerman`** (since 2026-12-03): both LaTeX
  templates load babel with `provide=*` (the ini mechanism), and babel
  26.x (TeX Live 2026.11) rejects the legacy name there outright
  (`'ngerman' not valid with the 'ini' mechanism` - a deliberate redirect
  in `locale/invalid/babel-ngerman.tex`). Under ini, `german` selects
  `babel-de.ini` with `hyphenrules = ngerman-x-latest`, i.e. the
  reformed 1996 orthography (verified: `Zu-cker`, not 1901 `Zuk-ker`).
  This drops support for pre-2026 TeX Live: there `german` could mean
  the 1901 orthography (babel-german < 3.0), which is why `ngerman` was
  used until then. Minimum supported TeX Live: 2026.11 (the dev host's).
- **Locale identifiers, two worlds**: canonical storage is Babel
  underscore form (`de_DE`), validated at input; the browser is the only
  consumer needing BCP 47 and gets it via exactly one conversion
  (`uiLocale()`: `_` -> `-`). Never reintroduce POSIX aliases or
  `.UTF-8` codesets (gen1's mistake), never scatter per-consumer
  fallback ladders.

## Known gaps and open items

- **User management / admin**: the `admin` flag and `role:admin`
  principal exist but gate nothing; `ims-initialize-db` marks every
  created user admin; a user changes the password in the settings, but
  there is **no reset for a forgotten password** (manual `pshell` +
  `hash_password` today). Natural first admin feature: user
  list / create / deactivate / reset behind `permission="admin"`, plus
  first-user-only admin default in the init script.
- **Recurring invoices with items** (a README limitation): the issue
  path of a periodic handles one sum only; a template draft with items
  is rejected when the periodic is created and guarded again at issue.
- **Gross aggregation**: dashboard figures are net sums and labeled
  "(net)"; true gross aggregation needs a stored gross/vat column or an
  items join - decide when the need is real.
- **VAT roadmap**: further treatments (intra-community supply of goods,
  export) via VAT.md § 8 checklist; KU-IdNr exclusivity revisit trigger
  and W-IdNr watch are recorded in VAT.md.
