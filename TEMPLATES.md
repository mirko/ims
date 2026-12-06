# Document templates and number generators - the plugin contract

The single entry point for authoring or changing invoice templates and
number generators: registries, the `features` schema, the render
context, and the string-ownership model. The LEGAL print obligations
(what a document must state by statute) live in VAT.md § 6 and overrule
anything here; this file owns the mechanics.

## Registries

Plugins are plain classes registered explicitly (no import-order magic):

    from ims.plugins import register_invoice_template, register_number_generator

Built-ins register in `plugins.load_builtin_plugins()`. The runtime
truth is `plugins.INVOICE_TEMPLATES` / `plugins.NUMBER_GENERATORS`
(dicts keyed by the plugin `id`, an opaque short string that must never
change once invoices reference it).

**Per-user scoping**: plugins are available to everybody by default;
setting a `users` attribute restricts them to the listed user ids and/or
usernames:

    class HouseTemplate(LatexTemplateBase):
        id = "ab12cd34"
        users = ["alice", 7]

Enforcement happens at three layers: `GET /api/refdata` lists only
plugins available to the requesting user; the invoice and settings
endpoints reject an unavailable plugin id as *unknown* (422 - existence
is not leaked); and the issuing pipeline re-checks availability, so
stored references (a periodic's template, a user's configured generator)
that get restricted later fail with a clean 409 instead of silently
rendering.

## Invoice templates

A template class provides `id`, `version`, `name`, `desc`,
`output_mime`, a `features` dict, and
`render(ctx) -> (source: str, final: bytes)`. LaTeX templates subclass
`plugins.invoice_templates._latex.LatexTemplateBase`, which supplies the
Jinja environment (LaTeX-safe delimiters `\VAR{...}`/`\BLOCK{...}`,
`StrictUndefined`) and the compile step; they only set `resource_dir`
(their package directory, also the source of vendored `.cls`/`.sty`
files) and keep a module-level `latex_to_pdf` import - tests monkeypatch
that name, and the conformance suite detects LaTeX plugins by it.

HTML templates (reference: `html_din5008`) render standard-delimiter
Jinja to HTML and compile via `renderers.html_to_pdf` (WeasyPrint,
lazily imported - an OPTIONAL dependency, `pip install ims[html]`; a
missing engine raises PluginError at render time, everything else keeps
working). They escape the context with `html.escape` and run WITHOUT
Jinja autoescape (the contract: values arrive pre-escaped - autoescape
on top would double-escape). The module-level `html_to_pdf` import is
the monkeypatch/detection seam, mirroring `latex_to_pdf`. PDF/A-3b
comes from WeasyPrint's `pdf_variant`, gated on the same
`invoice.einvoice and not draft` condition as pdfx in LaTeX.

### The `features` schema (load-bearing, not decorative)

The pipeline refuses to issue an invoice the template cannot render
correctly - a document is rejected, never rendered incompletely:

- `vat_treatments`: list of treatment ids the template renders
  correctly, including their mandatory notices and identifier lines.
- `vat_breakdown_multi_rate`: renders the per-rate breakdown required
  when items carry different VAT rates (§ 14 Abs. 4 Nr. 7 UStG).
- `languages`: REQUIRED whenever the template contains fixed wording
  (hardcoded "Gesamtbetrag" and the like); invoices in other locales are
  refused (422) - a mixed-language document must never render. Templates
  without the key must use only context-provided localized strings and
  thereby serve any locale.
- `items`: whether line items render; `preview`: draft rendering with a
  visible draft marker (`labels.draft`); `cancellation`: prints the formatted reference
  label; `salutation`/`body`/`footer`: prose capability flags;
  `multi_page`.
- `pdfa3`: the template CAN produce a PDF/A-3 conforming file and
  MUST do so whenever the render context carries
  `invoice.einvoice = true` (the LaTeX templates gate
  `pdfx [a-3b]` + a `filecontents*`-written `\jobname.xmpdata` on
  exactly that flag, so plain invoices compile without the baggage).
  REQUIRED for e-invoicing: while `user.einvoice` is on, the pipeline
  refuses templates without it, and after rendering the final PDF is
  post-processed - the XRechnung CII XML is attached (`xrechnung.xml`,
  AFRelationship /Alternative) and the Factur-X XMP extension merged
  in (`services/einvoice.py`). A template declaring `pdfa3` must
  therefore tolerate that its output is re-written by pikepdf/qpdf
  after the compile.
- `deprecated`: hidden for new invoices, still resolvable for stored
  ones.

`tests/test_template_conformance.py` runs every registered template
against its declarations - a declared capability that does not actually
render fails the suite. gbrief2 is the REFERENCE template: it must
support the full current feature set; new invoice-facing functionality
is not done until gbrief2 renders it.

### Render context

`services.issuing.build_render_context` produces plain data (templates
never see ORM objects or the session); the renderer-specific
`formatted_context` pass (in `plugins/invoice_templates/_context.py`)
locale-formats and escapes every user-controlled string. What templates
receive under `invoice.`:

- **Identity**: `number`, `draft`, `einvoice` (this render must
  produce the PDF/A-3 e-invoice container), `date_issued`, `date_service`
  (ONE formatted string, printed verbatim: a single date for a one-day
  period, named period labels for whole calendar months/years
  ("Juni 2026", "2026"), otherwise "start - end"), `date_due`,
  `businessyear_start`, `latex_language` (LaTeX plugins).
- **Parties**: `user` / `client` dicts (name variants, address,
  contact/bank fields, `country` `{id, name}`, `currency`,
  `locale_invoices`). Raw identifier fields (`user.vat_id`,
  `.tax_number`, `.ku_id`, `client.vat_id`) exist for placement freedom
  only - never print them as a set; the resolved slots below are the
  contract.
- **Identifiers**: `issuer_tax_id` (always) and `customer_tax_id`
  (reverse-charge pair, else None) - `{kind, label, value}` plus, for
  VAT ids only, `label_long`. `label` is the short kind-generic wording
  ("USt-IdNr.", "Steuernummer"); `label_long` the party-disambiguated
  form ("USt-IdNr. des Leistenden/Leistungsempfängers") for documents
  showing BOTH parties' ids. `label_long` deliberately does NOT exist
  for the other kinds: a template reaching for it outside the pair
  context fails loudly at render time rather than silently printing the
  short label.
- **Amounts**: `amount` (net), `amount_gross`, `vat_abs`, `vat_perc`,
  `vat_label`, `vat_excl_hint` - pre-formatted for the invoice locale
  (Babel; never `locale.setlocale`). Arithmetic contract: gross is
  derived **additively** (net + quantized VAT, per item and per
  invoice), never as an independent `net * (1 + rate)` rounding - the
  three figures printed on a document always sum exactly. The backend
  never derives net from gross.
- **Items**: `line_items` (`pos`, `desc`, `amount` = the LINE total,
  `quantity` locale-formatted or None, `unit` = raw UN/ECE Rec 20 code
  or None (e-invoice data; templates MAY print it, none does today),
  `vat_perc`, `vat_abs`, `amount_gross`) and `vat_groups` (`{perc,
  vat_abs, vat_label, vat_excl_hint, lines}` per rate). `with_quantities` is the derived
  invoice-level flag for template-wide layout decisions; the unit price
  is not part of the contract. `item_headers` (escaped, every key present or the whole value
  None): print as the item table's header row when set. `quantity` and
  `desc` are user captions; `amount` is ALWAYS the catalog label for
  what the column holds - `doc_label.column_sum` ("Summe") in quantity
  mode (line totals), `doc_label.column_price` ("Preis") otherwise -
  never user text (stored or submitted amount captions are accepted
  and dropped).
- **Prose**: `salutation`, `body`, `footer`, `valediction`,
  `payment_terms`, `signature` - resolved, substituted, escaped; empty
  string when deselected. Print what is there; no fallbacks in the
  template. Inline formatting (`**bold**`, `*italic*`,
  `++underline++`, `` `monospace` `` - a CommonMark inline subset -
  plus `[text]{.large}`, `[text]{.small}` and the whole-line
  `->centered<-`, see `_prose.py`)
  arrives ALREADY CONVERTED to the engine's markup
  (`\textbf`/`<strong>`/...; plain-text templates receive the bare
  words) - templates print prose verbatim and never parse markers.
  Sizes are `{\large ...}`/`{\small ...}` resp. spans at 1.1em/0.9em.
  A centered line is a full-width box inside the running text (HTML
  inline-block, LaTeX `\parbox[t]{\linewidth}` without any `\par`),
  so the prose's own line breaks still separate it: it centers within
  the width the template gives the field - a template that sets a
  field in a narrow box (g-brief2's 3.5in closing) centers it there.
- **Labels**: `labels` dict (`invoice`, `cancellation`, `date`, `draft`,
  `total`, `service_period`, `bank`, `iban`, `bic`, `invoice_number`,
  `invoice_number_short`) from the `doc_label.*` catalog entries. On
  cancellations `labels.cancellation` arrives FORMATTED with the
  original's number and date - printing it is a legal obligation
  (VAT.md § 6).
- **Notices**: `vat_notice` (possibly empty) - mandatory when the
  treatment prescribes one (VAT.md § 6).
- **Cancellation rendering**: `cancels` (`{number, date_issued}` or
  None). Cancellations print NO item lines and no header row - the
  reference imports the detail; the per-rate negated VAT breakdown and
  totals stay printed. Built-ins guard their item loops with
  `\BLOCK{if not invoice.cancels}`.
- **Draft marker**: when `draft` is true (previews), a visible draft
  marker must render, using the localized `labels.draft` catalog string
  ("ENTWURF"/"DRAFT") - never a hardcoded literal (`eso-pic` watermark
  in the LaTeX templates - not `draftwatermark`, which breaks the
  g-brief output routine).

### Payment-reminder letters

Plugins declaring `features["reminders"]` provide
`render_reminder(ctx) -> (source, final)`; LaTeX plugins get it from
`LatexTemplateBase` (renders `reminder.tex` from the plugin directory,
escaping the notice fields). The context is `notice.{name, re_line,
date_created, salutation, body, valediction, signature,
labels, user, client}` - prose arrives pre-substituted. The
placeholder set is `services.reminders.REMINDER_PLACEHOLDERS` (the UI
gets it through `/api/refdata`); beyond the chased invoice's own data
and the client/user name set it offers `::amount_due::` - what is
owed, today always the full gross -, `::amount_net::`/`::amount_gross::`
- the invoiced amounts -, `::date_due::` - the chased invoice's
original due date, empty without one -, `::reminder_count::` - notices
already created for the invoice before this one - and
`::reminder_ordinal::` - count + 1, the number of the letter being
written. There is NO deadline concept: once overdue, payment
is expected immediately; the only schedule is the internal
`invoices.remind_after` (when to nag the USER again, never printed). The letter must print the name
(subject/escalation label) and the reference line to the chased
invoice; it carries NO amounts table and no VAT content.

## String ownership - three layers, deliberately distinct

1. **Core l10n catalogs** (`data/l10n/<language>.json`, per invoice
   locale): legal notices (`vat_notice.*`), identifier labels
   (`tax_id_label.*`), the due-date label, and generic document labels
   (`doc_label.*`). Lookup falls back full locale -> language ->
   English. Adding a language = adding a catalog file with all keys;
   legal wording should be reviewed by a competent speaker.
2. **Prose prefill chain** (weakest to strongest): catalog baselines
   (`prose_default.*`, placeholder-bearing, gendered [organisation, Mr.,
   Mrs.] variant lists with fallback to variant [0]) < user-owned text
   presets (language-matched; the profile holds a reference to a default
   preset). Presets are pure form-fill helpers - never stored on the
   invoice; prose is substituted and frozen at issue. Prose defaults are
   template-independent (see DECISIONS.md); third-party templates may
   suggest a preset in their README but cannot ship defaults.
3. **Template-fixed wording** (hardcoded strings in the template
   source): part of the template's identity, bounded by
   `features["languages"]`.

## Built-in inventory

- `gbrief2` - PDF, customized g-brief2 class (vendored) with letterhead
  columns (sender/contact/bank) and the InfoBlock right of the address
  window; languages de/en. **THE REFERENCE TEMPLATE.**
- `scrlttr2` - PDF, KOMA-Script scrlttr2 (DIN 5008): configures the
  maintained class instead of forking it; bank details in the
  first-page footer; languages bounded only by the shared babel mapping
  (`renderers.LATEX_BABEL_LANGUAGES`).
- `html5008` - PDF via WeasyPrint (HTML/CSS, DIN 5008 form B):
  content parity with gbrief2 (letterhead info column, items,
  multi-rate, all treatments, cancellations, draft watermark,
  PDF/A-3b); language-neutral (catalog labels only, no `languages`
  bound). THE reference for HTML template plugins and the QA target
  for the HTML render pipeline.
- `htmlnova` - PDF via WeasyPrint (HTML/CSS): same feature set as
  html5008, different design language - document-facts panel beside
  the address window, one accent color, per-page footer strip carrying
  contact/bank/tax-id; window-envelope metrics as html5008.
  Language-neutral.
- `3460dc0e` (simple_text) - plain text, language-neutral (catalog
  labels only); doubles as the fast test target.

## Number generators

A generator provides `id`, `name`, `desc`, example outputs, and
`gen_nr(seq, ctx) -> str`. `seq` is the count of invoices issued BEFORE
this one in the business year (the claimed position minus one); the
context offers `invoice.businessyear_start` - derive year prefixes from
THAT, never from today's calendar year (non-January business years would
collide annually). Numbers must be deterministic in `(seq, ctx)`:
claiming and rendering happen in one transaction, and a rollback must be
able to reproduce the same number on retry.

A generator also provides `seq_of(number) -> seq`, the inverse of
`gen_nr`, so `seq_of(gen_nr(seq, ctx)) == seq`. It recovers only the
POSITION; any one-way, client-derived field in the number (e.g. the
hashed-name segment of the Fibonacci generator) carries no position and
is ignored. This is what lets `seq_position` be reconstructed from the
number alone for position-injective schemes (see ARCHITECTURE.md
§ Numbering).

`start` and `max` are NOT a shared, enforced contract. `start` is a
generator's own affair - the Fibonacci generator reads it to begin its
series at 5, skipping the degenerate leading 0,1,1,2,3; the padded and
prime generators ignore it. `max` is an informational hint of how large
the number string grows over a business year; nothing enforces it, so a
generator never hard-stops on it.

Shipped: `YearPaddedSequence` (zero-padded incremental),
`YearBase64Fibonacci` (non-linear, client-prefixed Fibonacci) and
`YearPrimeSequence` (the position-th prime, first invoice = 2).

## Authoring checklist

1. Pick a stable `id` - an opaque short string that must never change
   once invoices reference it; register in `load_builtin_plugins()` (or
   your own include).
2. Declare `features` honestly - the conformance suite will hold you to
   them, and the pipeline enforces them per invoice.
3. Use only context values; escape nothing yourself (the context arrives
   escaped for your renderer).
4. Print everything VAT.md § 6 mandates for the treatments you declare.
5. Add the template to the compile matrix in `tests/test_latex_template.py`
   if it is LaTeX (HTML compile coverage lives in
   `tests/test_html_template.py`); conformance picks it up
   automatically.
