# IMS

## Description

A small self-hosted invoice management system for freelancers and small businesses invoicing under German VAT law:
clients, invoices (items with quantities and per-line VAT rates, cancellations, recurring invoices),
payment reminders and dunning notices,
e-invoices (EN 16931: XRechnung XML in a ZUGFeRD/Factur-X hybrid PDF),
PDF generation from LaTeX or HTML/CSS templates,
and strictly gap-free per-business-year invoice numbering.
**The server needs no internet access** - it runs the same on an air-gapped host.

Pyramid 2 / SQLAlchemy 2 / marshmallow 4 backend,
server-rendered pages with Alpine.js and Bootstrap 5 (no build step);
see [ARCHITECTURE.md](ARCHITECTURE.md) for the design.

## Disclaimer

**Large chunks of this project are LLM-generated!**
Over the last literal decades of being a freelancer, I have always wanted to write my own invoice management tool.
Each of the many attempts failed due to my narrow-minded ideas of the perfect solution clashing with reality
(edge and corner cases, misunderstood and/or changing tax laws,
obvious cases I did not think about which would have needed large redesigns and tossing months of work, etc.).
Luckily I kept all those attempts,
documented my ideas and how I'd like it to be solved ideally,
my frustrations and why I was shelving it all once again.
That's what I started feeding different LLMs with in mid '26
and slowly - over once again quite a few iterations -
came up with a solution I'm actually using by now.

## Features

- **Offline-capable by default**:
  out of the box the IMS server opens no outbound connection and its pages load nothing from other hosts.
  - Frontend: all libraries are vendored and verified against registry integrity hashes -
    no CDN assets, no external fonts.
  - Documents: PDFs are rendered on the host -
    by a local LaTeX toolchain, or in-process by WeasyPrint for the HTML/CSS templates.
  - Reference data (country, currency, VAT-rate and unit-code lists)
    is mirrored as replaceable files with documented provenance ([SOURCES.md](src/ims/data/SOURCES.md)) -
    nothing is looked up at runtime.
  - No telemetry; no API calls leave the machine.

  Two optional functions use the network, each only when a user triggers it.
  VAT-ID verification queries the register from the user's browser, not from the server.
  E-mail delivery is the single server-side exception:
  the server talks to an SMTP host only once you configure one, and never otherwise.
- **Accounting integrity first**:
  invoice numbers are claimed transactionally per business year -
  no duplicates, no gaps, even under concurrent issuing;
  anything that would produce a legally incomplete document fails loudly *before* a number is consumed.
  The business year does NOT have to align with the calendar year:
  it may start on any day,
  and numbering, the year-paged list, the exports and the revenue overview all follow it.
- **Soll- or Ist-Versteuerung** (§ 16 / § 20 UStG)
  as a per-user setting, frozen while the business year is active:
  whether the invoice date or the payment date places an invoice in a business year
  for the year exports and the revenue overview -
  modelling the status the Finanzamt granted, never affecting numbering or document content.
- **Invoices**:
  drafts (raw stencils, freely editable) are consumed into immutable issued documents -
  or kept as reusable stencils
  ("issue, keep draft"; "save as new draft", also from an issued invoice under edit, which stays untouched);
  items with quantities, units and multiple VAT rates per invoice, or a plain one-sum amount;
  amounts are entered net or gross
  (by default following the client - organisation: net, person: gross - or fixed in the settings),
  while every document states net, VAT and gross;
  placeholder substitution
  (client/user names, due date, one-sum item description, e-invoice buyer reference and order number)
  frozen at issue time,
  with a notice when a text uses a placeholder the document has no value for;
  basic inline formatting in every prose field
  (`**bold**`, `*italic*`, `++underlined++`, `` `monospace` `` - CommonMark subset -
  plus `[larger]{.large}`, `[smaller]{.small}` and centered lines `->text<-`),
  rendered natively by LaTeX, HTML and plain-text templates alike and stripped from the e-invoice XML;
  corrections via cancellation (Stornorechnung) -
  or, for slips that never left the building,
  deletion/re-issue of the LAST invoice with loud GoBD warnings.
  The list view shows everything belonging to a year
  (issued, created, service period, paid, or still open - filterable)
  and exports a whole year's documents as one ZIP or as one merged PDF for printing.
- **VAT treatments** as an explicit, enforced model:
  standard, small business (§ 19 UStG), exempt, reverse charge, non-taxable abroad -
  each with its statutory notice on the document and its identifier rules checked before issuing
  (see [VAT.md](VAT.md), the legal single point of truth with verified statute links).
- **E-invoices (EN 16931 / XRechnung / ZUGFeRD)**:
  optionally (off by default), every issued invoice becomes a ZUGFeRD 2.3 / Factur-X hybrid -
  a PDF/A-3 with embedded XRechnung-profile CII XML
  (XRechnung is a CIUS of EN 16931, so conformance carries over) -
  fulfilling the German B2B e-invoicing mandate.
  The XML mirrors the stored invoice;
  for one-sum invoices the same single entry names the XML line (BT-153) and prints in the letter body,
  so the § 14 Abs. 4 Nr. 5 supply description cannot diverge between paper and XML.
  Cancellations are e-invoices too (type 384, referencing the original).
  E-invoices are marked as such in the list and detail views (badge + explicit yes/no),
  and the Download button grows a dropdown offering the hybrid PDF or the bare XRechnung XML for public-sector portals.
  Buyer reference / Leitweg-ID (with a per-client default; "-" when the client has none)
  and the buyer's order number are set per invoice.
  With e-invoicing on, the tooltips of the invoice form's fields name the EN 16931 code each one feeds into the XML
  (BT-2, BT-10, ...).
  Missing data (client e-mail, buyer reference, own phone/IBAN, a named line, due date or payment terms)
  refuses the invoice before a number is consumed;
  previews skip the PDF/A-3 wrapping for speed, issued documents always carry it.
- **Documents and numbering via plugins**:
  invoice templates and invoice-number generators are plain registered classes with a documented contract
  ([TEMPLATES.md](TEMPLATES.md), incl. an authoring checklist) -
  adding a letterhead or a numbering scheme means writing one class;
  a conformance test suite runs against every registered template,
  and a plugin can be restricted to named users (a personal letterhead stays personal).
  Shipped: LaTeX letterheads (g-brief2, scrlttr2),
  two HTML/CSS designs (a classic DIN 5008 letter and the modern "Nova",
  both rendered in-process by WeasyPrint - optional `ims[html]` extra - incl. PDF/A-3b e-invoice output)
  and a plain-text example template;
  number generators ship a zero-padded incremental scheme
  plus two non-linear demonstrations (Fibonacci and prime),
  each invertible back to its sequence position.
  Previews and drafts render with a DRAFT watermark.
- **E-mail delivery** (optional):
  with per-user SMTP configured (STARTTLS / SSL-TLS / cleartext, connection- and test-mail checks),
  an issued invoice is sent to the client with the PDF attached;
  for e-invoices you tick the parts like in the download menu -
  hybrid PDF and/or the bare XRechnung XML (both by default);
  their tooltips name the standard each part follows and where it is accepted
  (B2B per § 14 UStG, the federal portal OZG-RE wants the XML alone).
  Subject and body come from a localized default (or a per-client override),
  pre-filled with placeholders and editable per send;
  the recipient defaults to the client but can be redirected to yourself for reference,
  and every send can be BCC'd to your own address.
  Off until you set up SMTP.
- **Payment reminders / Mahnungen**:
  overdue invoices surface as dashboard cards;
  reminder letters (Zahlungserinnerung, 1./2. Mahnung - escalation by preset, no rigid enum)
  render on the same letterhead, keep an audit trail,
  and snooze/mute bookkeeping stays internal.
  Reminder actions unlock only once an invoice is actually overdue:
  past its printed due date or, when none is printed, 30 days after the invoice date -
  approximating the latest statutory default point (§ 286 Abs. 3 BGB);
  legally, a reminder could be sent earlier.
- **Recurring invoices (Dauerrechnungen)**:
  a protected template draft plus a schedule;
  due runs appear on the dashboard,
  service periods derive from the anchor date (no month-end drift).
- **Catalogs**:
  text presets (gendered salutations, per-language, reminder presets with printed subjects)
  and item presets (column captions form item "types", bulk authoring, unit codes).
- **Localized UI** (English and German, proper invoicing terminology)
  and localized documents (separate catalogs; de/en shipped);
  the document language is independent of the UI language.
- **VAT-ID verification (BZSt eVatR, Swiss UID register)**:
  one button in the client editor and on the invoice form
  checks the client's id against the register its prefix belongs to.
  Foreign EU ids get the BZSt qualified confirmation (§ 18e UStG) -
  the authority compares name and address;
  Swiss CHE numbers are checked against the federal UID register (active VAT number or not).
  IMS archives only real verdicts (verified / details not confirmed / mismatch / not valid);
  a refused or failed query is reported and stores nothing,
  and any edit of the attested data voids the verdict.
  Never automatic, and queried by your browser, not by the server.
- **Access protection**:
  Argon2id password hashes;
  login throttling (five failures lock a username for five minutes)
  whose response time does not reveal whether an account exists;
  a CSRF token on every state-changing request;
  HttpOnly cookies and a login that expires after 24 hours of inactivity;
  every query is scoped to the logged-in user, so another user's data answers 404.
- **Small footprint**:
  SQLite by default;
  a standard WSGI app (pserve/waitress, uwsgi, gunicorn, ...) light enough for router-class hardware -
  it runs, LaTeX rendering included, on a 128 MB MIPS device.
  The Argon2 password-hash memory cost is configurable for small-RAM hosts (see Production).

## Limitations (deliberate or not-yet)

- **Server-generated error messages are English** even in the German UI
  (API validation texts; localizing them needs an error-code contract, not a string sweep).
- **One currency and one VAT scheme per profile**;
  no per-invoice currency, no historical restatement.
- **No partial payments** - an invoice is open or paid.
- **Recurring invoices cannot have items**:
  a recurring invoice bills one sum, and a template draft with items is refused.
- **No advance/final invoice pairs** (§ 14 Abs. 5 UStG)
  and no interest/collection-cost calculation on dunning
  (deliberately: reminder letters chase exactly the invoiced amount).
- **Single instance, simple multi-user**:
  per-user data isolation exists, but there is no admin UI;
  users are created via CLI.
- **No password reset**:
  users change their password in the settings;
  a forgotten one has to be reset by hand on the server.
- **Cross-border VAT is advisory only**:
  IMS validates identifiers and notices, and warns -
  it does not decide place-of-supply questions.

## Screenshots

UI shown in English; the interface is fully available in German.
Regenerate against seeded demo data with [docs/screenshots/generate.py](docs/screenshots/generate.py).

| | |
|---|---|
| ![Dashboard](docs/screenshots/01-dashboard.png) Dashboard: overdue offer with reminder escalation, due periodic, revenue | ![Invoices](docs/screenshots/02-invoices-list.png) Invoice list: drafts (periodic template) and every state badge - paid, overdue, snoozed, cancelled/refunded, e-invoice, note |
| ![Invoice detail](docs/screenshots/03-invoice-detail.png) Invoice detail: e-invoice download dropdown (hybrid PDF / bare XRechnung XML), sectioned facts, one-page PDF, reminder history | ![Reminder letter](docs/screenshots/04-reminder-letter.png) A finished reminder letter on the invoice letterhead |
| ![Invoice form](docs/screenshots/05-invoice-form.png) Invoice form: verified VAT-ID (BZSt eVatR), cross-border advisory, VAT treatments, items with quantities/units, presets | ![Text presets](docs/screenshots/07-text-presets.png) Text preset editor: gendered salutations, per-field opt-out, reminder subject |
| ![Settings](docs/screenshots/06-settings.png) Settings: taxation and identifiers, frozen business essentials, e-invoicing | |

## Getting started

    python3 -m venv .venv
    .venv/bin/pip install -e ".[dev]"

    # create the schema (Alembic) and the first user; the user starts
    # with example text/item presets (skip with --no-examples)
    .venv/bin/ims-initialize-db development.ini --username admin

    .venv/bin/pserve development.ini
    # -> http://127.0.0.1:6543

PDF invoices come from two template families, each with its own runtime requirement -
install either or both:

- **LaTeX templates** (g-brief2, scrlttr2):
  `latexmk` or `pdflatex`, with KOMA-Script and the packages `csquotes`, `eso-pic`, `lmodern` and `xltabular`,
  plus `pdfx` for e-invoices
  (Debian: `texlive-latex-extra` and `lmodern`; `texlive-lang-german` adds German hyphenation);
  the customized `g-brief2` class ships vendored.
- **HTML/CSS templates** (DIN 5008 letter, Nova):
  the `html` extra (`pip install -e ".[dev,html]"`), which installs WeasyPrint,
  plus the pango system libraries (Debian: `libpango-1.0-0 libpangoft2-1.0-0`).

The plain-text invoice template works without either.

## Tests

    .venv/bin/python -m pytest

Tests that compile documents or drive a browser are skipped when their tool is missing:
a LaTeX toolchain, WeasyPrint, or the distribution's `chromium` and `chromium-driver`
(browser-test setup: [DEVELOPMENT.md](DEVELOPMENT.md)).

## Production

- Provide secrets via the environment; the app refuses to start without them:

      export IMS_AUTH_SECRET="$(openssl rand -hex 32)"
      export IMS_SESSION_SECRET="$(openssl rand -hex 32)"

- `production.ini` sets `ims.secure_cookies = true`;
  serve via HTTPS behind a reverse proxy and keep the `trusted_proxy` settings in sync.
- Schema upgrades: `alembic -c production.ini upgrade head`
  (idempotent; replays the whole pending chain, however many releases were skipped).
- The Argon2id password-hash memory cost defaults to 32 MiB (half the library default of 64 MiB).
  On memory-constrained hosts, lower it further via `ims.argon2_memory_cost` (KiB; the default is 32768).
  Applies to newly set passwords; existing hashes keep their embedded cost.

## Layout

    src/ims/
      models/       SQLAlchemy 2 models (request-scoped sessions)
      schemas/      marshmallow schemas (validation/serialisation)
      services/     issuing pipeline, e-invoices, reminders, e-mail, VAT-ID checks
      plugins/      number generators, invoice templates, renderers
      views/        pages (Jinja2) and JSON API under /api/
      templates/    page templates
      static/       app.js/app.css + vendored, version-pinned libraries
      migrations/   Alembic environment and revisions
    tests/          pytest + WebTest suite

## License

MIT, see [LICENSE](LICENSE).
Vendored third-party files keep their own licenses:
the frontend libraries under `src/ims/static/vendor/` (MIT),
the `g-brief2` LaTeX class (LPPL),
and the reference data listed in [SOURCES.md](src/ims/data/SOURCES.md).
