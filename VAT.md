# VAT treatment - single point of truth

This document specifies how IMS handles VAT (Umsatzsteuer) on invoices:
the legal requirements, the domain model, where each rule is implemented,
and what overrules what. It is the **authoritative reference for the
implementation**. Rules:

1. **The law overrules this document.** If a statement here contradicts
   the cited statutes, the statute wins and this document must be fixed.
2. **This document overrules the code.** If the code behaves differently
   from this document, one of the two has a bug - resolve deliberately
   and update both together.
3. **Any change to VAT behaviour (code, wording, model, UI) must update
   this document in the same commit.**

Statutes were verified against <https://www.gesetze-im-internet.de> on
2026-07-04. The scope is a German issuer; invoices are governed by German
invoicing law regardless of the recipient's country.

---

## 1. Legal foundations

| Norm | What it says (for this tool) |
|---|---|
| [§ 14 Abs. 4 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14.html) | Mandatory invoice contents. Nr. 2: the issuer's **Steuernummer or USt-IdNr** ("oder" - one suffices). Nr. 7: the consideration **broken down by tax rate** and by individual exemptions. Nr. 8: the tax rate and amount, **or a notice that an exemption applies**. |
| [§ 19 UStG](https://www.gesetze-im-internet.de/ustg_1980/__19.html) | Kleinunternehmer (small business): no VAT charged at all. Thresholds since 2025: prior-year turnover <= 25 000 EUR and current-year <= 100 000 EUR. A property of the **issuer**, not of an individual invoice. |
| [§ 34a UStDV](https://www.gesetze-im-internet.de/ustdv_1980/__34a.html) | Simplified invoice for § 19 issuers (since 2025). Still requires an issuer identifier: Steuernummer, USt-IdNr **or Kleinunternehmer-IdNr (KU-IdNr)** - the only place the KU-IdNr is a lawful invoice identifier. Requires an explicit statement that the § 19 exemption applies. |
| [§ 14a UStG](https://www.gesetze-im-internet.de/ustg_1980/__14a.html) | Cross-border: reverse-charge services into the EU (Abs. 1), intra-community supplies (Abs. 3), triangular transactions (Abs. 7) require **specifically the USt-IdNr of BOTH parties** and (Abs. 1/§ 13b) the notice "Steuerschuldnerschaft des Leistungsempfängers". No identifier fallback exists here. |
| [§ 33 UStDV](https://www.gesetze-im-internet.de/ustdv_1980/__33.html), § 34 UStDV | Exceptions (small-amount invoices <= 250 EUR, tickets): no identifier/recipient/number required. **IMS never produces these** - it always issues full invoices; stating more than required is always permitted, so IMS enforces the full rules unconditionally. |
| [§ 139b AO](https://www.gesetze-im-internet.de/ao_1977/__139b.html) | The personal 11-digit "Steuer-ID" (steuerliche Identifikationsnummer) exists for **natural persons only** and is **not** a valid invoice identifier. Do not confuse it with the Finanzamt-issued Steuernummer. A GmbH has no Steuer-ID but always has a Steuernummer. |
| [§ 139c AO](https://www.gesetze-im-internet.de/ao_1977/__139c.html) | Wirtschafts-Identifikationsnummer (W-IdNr), rolling out since 2024 to all businesses. Currently **not** a § 14 invoice identifier; watch for future changes before adding it. |

Terminology, because it is chronically confused:

- **Steuernummer** - issued by the Finanzamt to every registered business
  (freelancer, Kleinunternehmer, GmbH alike). Valid invoice identifier.
- **USt-IdNr** (VAT ID) - issued by the BZSt on request; needed for
  intra-EU business. Valid invoice identifier. Privacy-preferred over the
  Steuernummer (which reveals the tax district and is a fraud vector).
- **KU-IdNr** - EU small business scheme identifier (since 2025). Valid
  identifier **only** on § 34a small-business invoices.
- **Steuer-ID / IdNr** - personal, natural persons only, **never valid on
  invoices**. IMS has no field for it, deliberately.

---

## 2. Domain model

### 2.1 Treatments (the central enum)

Whether and **why** VAT is absent decides the mandatory wording, so it is
an explicit enum on the invoice (`invoices.vat_treatment`), never derived
from missing rates. **One treatment per invoice**; genuinely mixed
supplies (e.g. a taxed and an exempt service) belong on separate
invoices.

Defined in `src/ims/refdata.py` (`VAT_TREATMENTS`) - machine-readable
flags only, **no wording** (wording lives in the l10n catalogs, § 4):

| id | with_vat | issuer | requires_vat_ids | legal basis |
|---|---|---|---|---|
| `standard` | true | `regular` | false | § 14 Abs. 4 |
| `small_business` | false | `small_business` | false | § 19 / § 34a |
| `exempt` | false | `regular` | false | e.g. § 4 UStG, § 14 Abs. 4 Nr. 8 |
| `reverse_charge` | false | `any` | true | § 13b / § 14a / Art. 196 VAT Directive |

Flag semantics:

- `with_vat` - VAT rates and amounts appear on the invoice.
- `issuer` - who may use it: `regular` = user has a VAT scheme configured
  (`users.vats_id` set), `small_business` = user has none
  (`users.vats_id IS NULL`, the § 19 profile), `any` = both.
- `requires_vat_ids` - the USt-IdNr of **both** parties must exist and be
  printed; the identifier chain (§ 3.2) is suspended.

Not yet modeled (extension candidates, see § 8): intra-community supply
of goods, export to third countries, OSS/destination-country B2C.

### 2.2 Identifier fields

| Field | Meaning | Constraints |
|---|---|---|
| `users.tax_number` | Finanzamt Steuernummer | **mandatory** (every business has one; universal § 14 fallback identifier; part of `set_up`) |
| `users.vat_id` | USt-IdNr | optional; required for reverse charge; mutually exclusive with `ku_id` |
| `users.ku_id` | KU-IdNr | optional; only storable on small-business profiles (`vats_id` NULL); mutually exclusive with `vat_id` |
| `clients.vat_id` | recipient's USt-IdNr | optional; required before a reverse-charge invoice can be issued to that client |

Two of these constraints are **design decisions, not legal
requirements** - flagged here so nobody mistakes them for law:

- *Mandatory Steuernummer*: the law demands only ONE identifier on each
  invoice (§ 14 Abs. 4 Nr. 2 - Steuernummer *or* USt-IdNr). IMS requires
  the Steuernummer in the profile anyway because every German business
  has one, which guarantees the resolution (§ 3.2) always holds a lawful
  fallback and spares the user reasoning about which identifier they
  need. A profile with only a USt-IdNr would be legally sufficient; IMS
  chooses not to model it.
- *EU-identifier exclusivity*: a taxpayer may lawfully hold BOTH a
  USt-IdNr and a KU-IdNr (the EU scheme does not revoke an existing
  USt-IdNr). IMS stores at most one because the resolution prints the
  USt-IdNr whenever present - lawful on § 34a invoices too - so a second
  stored identifier could never appear on any document. A small business
  holding both simply enters the USt-IdNr. Should a treatment ever
  *need* the KU-IdNr specifically, this decision must be revisited.

The third constraint IS legal: `ku_id` only on small-business profiles,
because the EU small business scheme presupposes a § 19-type exemption.
Whether the stored EU identifier fits a given treatment is checked at
issue time.

### 2.3 Issuer type

`users.vats_id` is the switch: `NULL` = small-business (§ 19) profile
(the settings page calls it "I do not state VAT"); set = regular profile,
and it selects the country's rate list (`refdata.vat_rates`) offered for
items. This field is frozen while the business year contains effective
invoices (see ARCHITECTURE.md, business essentials freeze).

---

## 3. Enforcement (backend - the authority)

All enforcement lives in `src/ims/services/issuing.py` and runs inside
`issue()` **before a sequence number is claimed**, so a rejected invoice
never consumes a number. Violations raise `InvoiceValidationError(field,
message)` which the API maps to `422 {"errors": {field: [message]}}`.
The frontend mirrors some rules for UX (§ 5) but is **never** the
authority.

Check order in `issue()`:

1. `user.set_up` (else `PluginError` -> 412: profile incomplete)
2. template exists and is available to the user (else 412; the API view
   pre-checks and answers 422 "unknown template")
3. number generator exists/available (else 412)
4. `_check_vat_consistency` (§ 3.1)
5. `_check_template_capabilities` (§ 3.3)
6. `resolve_issuer_tax_ids` (§ 3.2)
7. date window, due date, placeholder substitution, amount from items
8. claim sequence number, render

### 3.1 Consistency (`_check_vat_consistency`)

- Treatment must exist (schema also validates membership).
- **Issuer match**: `issuer == "regular"` requires `vats_id` set;
  `issuer == "small_business"` requires `vats_id` NULL; `any` accepts
  both.
- **Rates match the treatment**:
  - `with_vat` true: every item needs a `vat_perc` (an explicit `0.00`
    zero rate is allowed; a rate-less item would be a hidden mixed
    treatment -> 422 on `items`). Without items, the invoice-level
    `vat_perc` is required.
  - `with_vat` false: no `vat_perc` anywhere (invoice or items) -> 422
    on `vat_perc` otherwise.
- **VAT IDs** (`requires_vat_ids`): `users.vat_id` and `clients.vat_id`
  must both be set -> 422 on `vat_treatment` naming the missing side.

### 3.2 Identifier resolution (`resolve_issuer_tax_ids`)

**Exactly one issuer identifier appears per invoice** ("oder" in § 14
Abs. 4 Nr. 2 and § 34a). Resolution order:

1. `requires_vat_ids` treatments: **no choice** - the pair
   `supplier_vat_id` + `customer_vat_id` (§ 14a). The chain below does
   not apply.
2. `vat_id` if set (privacy-preferred).
3. `ku_id` if set **and** treatment is `small_business` (§ 34a is its
   only legal basis). For any other treatment the chain skips it.
4. `tax_number` if set.
5. Nothing usable -> 422 on `vat_treatment` (e.g. a profile whose only
   identifier is a KU-IdNr attempting a `standard` invoice).

### 3.3 Template capabilities (`_check_template_capabilities`)

Templates declare `features` (see § 6); declarations are **load-bearing**:
an invoice a template cannot render correctly is rejected (422 on
`template_id`), never rendered incompletely. Checked:

- `features.vat_treatments` must contain the invoice's treatment.
- `features.items` must be truthy if the invoice has items.
- `features.vat_breakdown_multi_rate` must be true if items carry more
  than one distinct rate (§ 14 Abs. 4 Nr. 7 requires the per-rate
  breakdown).

### 3.4 Cancellations and periodics

Cancellations copy `vat_treatment` from the original and re-run the full
validation at issue time (so e.g. removing a client's VAT ID after a
reverse-charge invoice makes the *cancellation* fail with 422 - fix the
client first). Periodic issuance copies the treatment from the template
invoice and validates likewise.

---

## 4. Wording (l10n catalogs)

All language-specific document strings live in
`src/ims/data/l10n/<language>.json` - **never in Python code, no
language conditionals in code**. Lookup (`src/ims/l10n.py`) falls back
full locale -> language -> English; adding a language = adding a file.
Selected by the **user's invoice locale** (`users.locale_invoices`),
escaped by the active renderer (LaTeX escaping for the g-brief template,
none for plain text).

Keys relevant to VAT:

- `vat_notice.<treatment id>` - the mandatory notice; `standard` has
  none (key absent -> empty string). Current wording (de): § 19 notice
  for `small_business`, "Die Leistung ist umsatzsteuerfrei." for
  `exempt`, "Steuerschuldnerschaft des Leistungsempfängers
  (Reverse-Charge-Verfahren)." for `reverse_charge`.
- `tax_id_label.<kind>` - labels for the identifier kinds
  (`tax_number`, `vat_id`, `ku_id`, `supplier_vat_id`,
  `customer_vat_id`). Labels only - values are never embedded into
  catalog strings.

---

## 5. Frontend (mirror, not authority)

`src/ims/static/js/app.js` + `src/ims/templates/invoice_form.jinja2`.
Everything here is UX convenience; the backend re-checks all of it:

- Treatment `<select>` filtered by issuer type (`availableTreatments`):
  small-business profiles see `small_business`/`reverse_charge`, regular
  profiles `standard`/`exempt`/`reverse_charge`. Default: `standard`,
  or `small_business` when `users.vats_id` is NULL.
- Template `<select>` filtered by `features.vat_treatments`
  (`templatesForTreatment`); switching treatment deselects an
  incompatible template.
- VAT inputs (rate selects, net/gross entry mode) render only for
  `with_vat` treatments; switching to a no-VAT treatment clears all
  rates.
- A warning appears when the chosen treatment `requires_vat_ids` and the
  selected client lacks one (`clientMissingVatId`).
- Settings page, "Taxation" fieldset - ordered so the decision flows
  top-down: (1) issuer type first (VAT scheme select + "I do not state
  VAT" checkbox; frozen while the business year is active), because it
  decides which identifiers even apply; (2) the Steuernummer as a
  required field (with the personal-Steuer-ID warning); (3) the
  "additional EU identifier" radio (none / USt-IdNr / KU-IdNr) revealing
  the matching input. The KU-IdNr option is visible but disabled for
  regular profiles, stating that it requires the small-business profile
  (hiding it entirely proved confusing), and deselects itself when the
  profile switches to a VAT scheme. Only the selected identifier is
  submitted.
- **Net/gross entry mode** (`vatIncl`, only under `with_vat`
  treatments): an *interpretation* of the numbers typed into the amount
  fields, never tax logic. Rationale: prices are agreed gross with
  consumers (end prices incl. VAT; no input-VAT deduction) but net with
  businesses ("zzgl. USt."), so the form lets the user type the number
  that was actually agreed. `defaults.vat_incl` (user profile): 0 =
  derive from the selected client's entity (organisation -> net, private
  person -> gross), 1 = always net, 2 = always gross. When the mode
  flips (manually, via client selection, or after prefilling stored net
  amounts in edit-as-new), the typed values are converted so their
  economic net value is preserved; switching to a no-VAT treatment keeps
  face values (the agreed price is the final price). The mode never
  reaches the backend: the payload always carries net amounts, the model
  stores net, and every rendered invoice states net, VAT and gross
  (§ 14 Abs. 4 Nr. 7/8) regardless of how the amounts were entered.
  Cent note: deriving net from a typed gross rounds to two decimals, so
  the re-derived gross can differ from the typed figure by at most one
  cent in rare boundary cases - the invoice itself is always internally
  consistent (gross = stored net + computed VAT).

The treatment travels in the invoice payload as `vat_treatment`;
reference data (`GET /api/refdata`) exposes `vat_treatments` with the
flags so the frontend never hardcodes them.

### Cross-border advisory (frontend, not enforcement)

When the selected client's country differs from the issuer's, the invoice
form shows an inline hint and - at issue time - an advisory dialog
instead of the plain confirm. It states that the applicable VAT rules
depend on factors IMS does not model or verify, names example factor
classes with statute links (goods vs. services and place of supply,
§ 3a UStG / Art. 44 ff. VAT Directive; B2B reverse charge, § 13b;
intra-community supply conditions, § 6a; distance sales / OSS threshold,
§ 3c; export evidence, § 6; special place-of-supply cases), and requires
the user to confirm they verified the treatment themselves. This is
deliberately advisory: the pipeline's hard rules run regardless, but
correctness of a cross-border invoice beyond those basics is explicitly
the user's responsibility - IMS must never suggest otherwise.

Like the rest of the web interface, the dialog's strings are English
only (see "UI language" in ARCHITECTURE.md) - the l10n catalogs localize
document strings, not UI text.

---

## 6. Rendering contract (what templates MUST print)

The context builder
(`src/ims/plugins/invoice_templates/_context.py`) hands templates
ready-made, locale-correct, renderer-escaped values. A template that
declares a treatment in `features.vat_treatments` **must print**:

- `invoice.vat_notice` (string, possibly empty) - the mandatory
  treatment notice.
- `invoice.tax_ids` - list of `{kind, label, value}`. This is the
  pipeline's **resolved selection** (§ 3.2), not the set of configured
  identifiers: exactly one entry, or the supplier/customer pair for
  reverse charge - iterating over it is safe and is why the built-in
  templates loop. Structured on purpose: templates decide formatting and
  placement (e.g. `label: value`, footer block, letterhead). Raw fields
  (`invoice.user.vat_id`, `.tax_number`, `.ku_id`,
  `invoice.client.vat_id`) are also in the context, but ONLY for
  placement freedom - a template must never print them as a set; the
  exactly-one rule is asserted on the rendered output of both built-in
  templates.
- Under `standard` with items: the per-rate breakdown
  (`invoice.vat_groups`: `{perc, vat_abs, lines}` per rate) - this is
  what `features.vat_breakdown_multi_rate` asserts.
- Amounts: `invoice.amount` (net), `invoice.amount_gross`,
  `invoice.vat_abs` (single value or absent), all pre-formatted for the
  invoice locale (Babel; never `locale.setlocale`). Arithmetic contract:
  gross is derived **additively** (net + quantized VAT, per item and per
  invoice), never as an independent `net * (1 + rate)` rounding - the
  three figures printed on a document always sum exactly. The backend
  never derives net from gross; the only gross->net conversion in the
  system is the frontend entry mode's division by `(1 + rate/100)`
  (subtracting `rate%` of the gross would be wrong - adding and removing
  VAT are not the same operation mirrored).

Built-in templates: `latex_gbrief` (PDF; German only, see below) and
`simple_text` (text; language-neutral), both declaring all four
treatments + multi-rate breakdown.

### String ownership layers (who localizes what)

Three layers, deliberately distinct - do not merge them:

1. **Core l10n catalogs** (`data/l10n/*.json`, per invoice locale):
   legal notices (`vat_notice.*`), identifier labels (`tax_id_label.*`),
   the due-date label, and generic document labels (`doc_label.*` -
   invoice/cancellation/date/total/service period/VAT line) that
   language-neutral templates draw from the context
   (`invoice.labels`, `group.vat_label`, `invoice.vat_label`).
2. **Plugin-owned defaults** (`features["defaults"]`, keyed by language
   and entity): editable *prefill suggestions* for the form fields. They
   ship with the template plugin on purpose - third-party templates must
   be able to provide their own without touching core catalogs. They are
   proposals the user edits, never enforced wording.
3. **Template-fixed wording** (hardcoded strings in the template source,
   e.g. g-brief's "Gesamtbetrag", "zzgl. ... Umsatzsteuer", subject
   line): part of the template's identity. A template containing such
   strings MUST declare `features["languages"]` (g-brief: `["de"]`);
   the pipeline rejects invoices in other locales with 422 - a
   mixed-language document must never render. Templates without the key
   must use only context-provided localized strings and thereby serve
   any locale (English catalog fallback applies).

---

## 7. Invariants (tested)

`tests/test_vat.py`, `tests/test_latex_template.py`, `tests/test_l10n.py`:

- Issuer/treatment mismatches, rate/treatment mismatches, missing VAT
  IDs, template capability violations -> 422 with the documented field.
- Rendered documents contain the localized notice and exactly one
  identifier (or the reverse-charge pair) - asserted on the decoded
  output, not just the model.
- KU-IdNr resolution: used on small-business invoices without VAT ID;
  rejected as sole identifier for `standard`.
- Zero-rated (`0.00`) items pass under `standard`; rate-less items fail.
- A validation failure never consumes an invoice number (numbering
  integrity, see ARCHITECTURE.md).

---

## 8. Extending

**Adding a treatment** (e.g. `intra_community_supply`, `export`):

1. Check the statute; note it in § 1 above.
2. Add the entry to `refdata.VAT_TREATMENTS` (flags only).
3. Add `vat_notice.<id>` to every l10n catalog.
4. Extend `_check_vat_consistency` / `resolve_issuer_tax_ids` if the
   treatment carries requirements the flags cannot express.
5. Declare it in the `features.vat_treatments` of templates that can
   render it.
6. Add tests (rendered-output assertions included).
7. **Update this document.**

**Adding a language**: add `data/l10n/<language>.json` with all
`vat_notice.*` and `tax_id_label.*` keys. Legal wording should be
reviewed by a competent speaker - these are statements with legal effect.

**Out of scope (deliberate)**: mixed treatments on one invoice,
Kleinbetragsrechnungen (§ 33 UStDV), OSS/destination-country VAT,
W-IdNr as identifier (not yet lawful for § 14), non-German issuer law.
