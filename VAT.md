# VAT and invoicing law - single point of truth

This document specifies how IMS handles VAT (Umsatzsteuer) and the
invoicing rules of German tax law: the legal requirements, the domain
model, where each rule is implemented, and what overrules what. It is the **authoritative reference for the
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
| [§ 14 Abs. 4 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14.html) | Mandatory invoice contents. Nr. 2: the issuer's **Steuernummer or USt-IdNr** ("oder" - one suffices). Nr. 4: a **consecutive number** from one or more number series, assigned ONCE by the issuer to identify the invoice ("fortlaufende Nummer mit einer oder mehreren Zahlenreihen, die ... einmalig vergeben wird") - see § 7c. Nr. 5: quantity and kind of the supply (**"Menge und Art (handelsübliche Bezeichnung)"** for goods, "Umfang und Art" for services) - the description must identify the supply; per BFH XI R 28/18 (10.07.2019) and BMF v. 01.12.2021 (UStAE 14.5/15.2a) "handelsüblich" is no extra hurdle, adequacy follows trade level and value, but a bare generic label ("Leistung") is not enough. Nr. 6: the **time of the supply** - IMS prints the service period. Nr. 7: the consideration **broken down by tax rate** and by individual exemptions. Nr. 8: the tax rate and amount, **or a notice that an exemption applies**. |
| [§ 16 UStG](https://www.gesetze-im-internet.de/ustg_1980/__16.html) | Soll-Versteuerung is the DEFAULT: "Die Steuer ist, soweit nicht § 20 gilt, nach vereinbarten Entgelten zu berechnen" - VAT by agreed consideration (invoice/supply date). |
| [§ 20 UStG](https://www.gesetze-im-internet.de/ustg_1980/__20.html) | Ist-Versteuerung (by payment received) ON APPLICATION to the Finanzamt; eligible: prior-year Gesamtumsatz <= 800 000 EUR, no bookkeeping duty, or freie Berufe - IMS's audience virtually always qualifies. |
| [§ 19 UStG](https://www.gesetze-im-internet.de/ustg_1980/__19.html) | Kleinunternehmer (small business): no VAT charged at all. Thresholds since 2025: prior-year turnover <= 25 000 EUR and current-year <= 100 000 EUR. A property of the **issuer**, not of an individual invoice. |
| [§ 34a UStDV](https://www.gesetze-im-internet.de/ustdv_1980/__34a.html) | Simplified invoice for § 19 issuers (since 2025). Still requires an issuer identifier: Steuernummer, USt-IdNr **or Kleinunternehmer-IdNr (KU-IdNr)** - the only place the KU-IdNr is a lawful invoice identifier. Requires an explicit statement that the § 19 exemption applies. |
| [§ 14a UStG](https://www.gesetze-im-internet.de/ustg_1980/__14a.html) | Cross-border: reverse-charge services into the EU (Abs. 1), intra-community supplies (Abs. 3), triangular transactions (Abs. 7) require **specifically the USt-IdNr of BOTH parties** and (Abs. 1/§ 13b) the notice "Steuerschuldnerschaft des Leistungsempfängers". No identifier fallback exists here. |
| [§ 33 UStDV](https://www.gesetze-im-internet.de/ustdv_1980/__33.html), § 34 UStDV | Exceptions (small-amount invoices <= 250 EUR, tickets): no identifier/recipient/number required. **IMS never produces these** - it always issues full invoices; stating more than required is always permitted, so IMS enforces the full rules unconditionally. |
| [§ 139b AO](https://www.gesetze-im-internet.de/ao_1977/__139b.html) | The personal 11-digit "Steuer-ID" (steuerliche Identifikationsnummer) exists for **natural persons only** and is **not** a valid invoice identifier. Do not confuse it with the Finanzamt-issued Steuernummer. A GmbH has no Steuer-ID but always has a Steuernummer. |
| [§ 139c AO](https://www.gesetze-im-internet.de/ao_1977/__139c.html) | Wirtschafts-Identifikationsnummer (W-IdNr), rolling out since 2024 to all businesses. Currently **not** a § 14 invoice identifier; watch for future changes before adding it. |
| [§ 31 Abs. 5 UStDV](https://www.gesetze-im-internet.de/ustdv_1980/__31.html) | A correcting document that specifically and unambiguously references the original invoice need only carry the changed information - the legal basis for terse cancellations (the printed reference imports the original's supply description). Verified 2026-07-08. |
| [§ 3a UStG](https://www.gesetze-im-internet.de/ustg_1980/__3a.html) | Place of supply for services: B2B at the recipient's seat (Abs. 2), third-country B2C catalog services at the recipient (Abs. 4) - the legal basis of `non_taxable_abroad`. Verified 2026-07-07. |
| [§ 14 Abs. 2 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14.html) | The duty to invoice attaches to the individual supply: for a supply to another business the invoice is due within six months, and as an **e-invoice** when supplier and recipient are both domestic. Hence e-invoicing is a per-invoice matter, not a yearly status. Verified 2026-12-06. |
| [§ 14 Abs. 3 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14.html) | Authenticity of origin, **integrity of content** and legibility of an invoice must be ensured; integrity means the particulars this law requires were not changed. Verified 2026-12-06. |
| [§ 14 Abs. 5 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14.html) | Payments received before the supply are invoiced under the same rules; a final invoice must deduct the payments on account and the tax on them. **Not modelled by IMS** (§ 8). Verified 2026-12-06. |
| [§ 14b Abs. 1 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14b.html) | The issuer keeps a **copy of every invoice issued for eight years**, counted from the end of the calendar year of issue; for the whole period it must satisfy § 14 Abs. 3 Satz 1. Verified 2026-12-06. |
| [§ 17 UStG](https://www.gesetze-im-internet.de/ustg_1980/__17.html) | When the taxable amount of a supply changes or the supply is reversed (Abs. 2 Nr. 3), the supplier corrects the tax owed and the recipient the input tax deducted - why a cancellation still prints the negated per-rate VAT breakdown. Verified 2026-12-06. |
| [§ 146 Abs. 4 AO](https://www.gesetze-im-internet.de/ao_1977/__146.html) | A record must not be changed in a way that the original content can no longer be determined, nor so that it stays uncertain whether a change is original or later. Verified 2026-12-06. |
| [§ 147 AO](https://www.gesetze-im-internet.de/ao_1977/__147.html) | General retention of records (Abs. 3: accounting vouchers eight years); § 14b UStG is the specific rule for invoices. Verified 2026-12-06. |
| [GoBD](https://ao.bundesfinanzministerium.de/ao/2026/Anhaenge/BMF-Schreiben-und-gleichlautende-Laendererlasse/Anhang-33/anhang-33.html) | BMF letter of 28.11.2019 (IV A 4 - 0316/19/10003:001, BStBl I S. 1269), amended 11.3.2024 - the administration's reading of §§ 145-147 AO for IT-based records; not a statute. Rz. 36: business transactions are recorded completely and without gaps. Rz. 58/107: the § 146 Abs. 4 AO rule. Rz. 59 with Beispiel 4: an invoicing system must be able to show outgoing invoices with their ORIGINAL content even after master data changed. Rz. 108: information once entered must not be overwritten, deleted or changed without marking. It says nothing about invoice numbers. Verified 2026-12-06. |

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
| `non_taxable_abroad` | false | `any` | false | § 3a UStG (place of supply) |
| `reverse_charge` | false | `any` | true | § 13b / § 14a / Art. 196 VAT Directive |

Flag semantics:

- `with_vat` - VAT rates and amounts appear on the invoice.
- `issuer` - who may use it: `regular` = user has a VAT scheme configured
  (`users.vats_id` set), `small_business` = user has none
  (`users.vats_id IS NULL`, the § 19 profile), `any` = both.
- `requires_vat_ids` - the USt-IdNr of **both** parties must exist and be
  printed; the identifier chain (§ 3.2) is suspended.

`non_taxable_abroad` is a DIFFERENT legal category than `exempt`:
§ 4 exempts a supply that IS taxable in Germany; § 3a places the supply
outside Germany, so German VAT never attaches ("nicht steuerbar", not
"steuerfrei") - different notice, different USt-Voranmeldung line.
Covers services to foreign businesses (§ 3a Abs. 2) and the § 3a Abs. 4
catalog services to third-country consumers. `issuer: any` on purpose -
place-of-supply rules bind small-business issuers equally, and the § 19
notice would be inapposite abroad. No counterparty identifier is
required (B2C third country is lawful); the issuer's own identifier
resolves through the normal chain.

Not yet modeled (extension candidates, see § 8): intra-community supply
of goods, export to third countries (GOODS - the § 6 Ausfuhrlieferung;
services to third countries are covered by `non_taxable_abroad`),
OSS/destination-country B2C.

### 2.2 Identifier fields

| Field | Meaning | Constraints |
|---|---|---|
| `users.tax_number` | Finanzamt Steuernummer | **mandatory** (every business has one; universal § 14 fallback identifier; part of `set_up`) |
| `users.vat_id` | USt-IdNr | optional; required for reverse charge; mutually exclusive with `ku_id` |
| `users.ku_id` | KU-IdNr | optional; only storable on small-business profiles (`vats_id` NULL); mutually exclusive with `vat_id` |
| `clients.vat_id` | recipient's USt-IdNr | optional; required before a reverse-charge invoice can be issued to that client |

Both `vat_id` columns are stored **canonical**: separators of any kind
dropped, upper-cased (`fr 40 303.265.045` -> `FR40303265045`), however
typed - the form printed on
documents, sent to the BZSt and written to the e-invoice XML. The
Steuernummer and the KU-IdNr keep their separators (they are part of
the format).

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

### 2.2a Verifying a client's USt-IdNr (BZSt eVatR, § 18e UStG)

The client editor and the invoice form offer a **user-triggered**
qualified confirmation (qualifizierte Bestätigungsabfrage) of the
client's USt-IdNr via the BZSt eVatR REST API - the German
counterpart to a plain VIES lookup, and the one that matters legally:
for intra-Community supplies the qualified confirmation supports the
good-faith protection of
[§ 6a Abs. 4 UStG](https://www.gesetze-im-internet.de/ustg_1980/__6a.html)
([§ 18e UStG](https://www.gesetze-im-internet.de/ustg_1980/__18e.html)
is the statutory basis of the procedure). The authority - not IMS -
compares the stored client name/street/ZIP/city against the member
state's register and answers per-field match letters (A match,
B mismatch, C not requested, D not disclosed).

The outbound HTTP call is made by the **browser**, not by the IMS
server (the API is CORS-open): app.js queries the BZSt and submits
the raw response to `/api/clients/{id}/vat-check`, where
`services/vatcheck.py` validates its shape (flat scalar object,
`evatr-*` status, A-D letters, bounded size) and derives the verdict.
The server therefore stays fully offline; only the user's browser
needs internet, and only for this button. Accepted trade-off
(DECISIONS.md): the archive records what the browser claims the BZSt
answered - since the BZSt does not sign its responses, a
server-fetched archive would be equally self-recorded.

Outcome mapping (persisted on the client as `vat_check_status` /
`vat_check_at` / `vat_check_result`, the full response archived for
documentation). Classification goes by the `evatr-*` code per the API
spec, never by HTTP status ("not issued" is a verdict sent with 404):

- **verified** - id valid (`evatr-0000`, or `evatr-2008`: valid with a
  special case for the qualified part) and EVERY compared detail
  confirmed (all four letters A);
- **unverified** - id valid, at least one detail mismatched (any B);
- **valid** - id valid, details not (fully) confirmed: not requested
  (C), not disclosed by the member state (D) or absent. Deliberately not
  "verified": the authority confirmed nothing about name/address;
- **failed** - the authority says the id is not issued / not valid
  (`evatr-2001`, `-2002`, `-2006`).

Every other answer carries **no verdict** and is NOT archived - a
stored verdict stays: malformed query (`0002`, `0005`, `0012`, `2003`,
`0007`), the requester's own id not accepted (`0004`, `2005`, `0006`),
the session quota (`0008`), and service failures / unlisted codes. The
user sees the BZSt code and what to check. A transport failure is not a
verdict either: the browser shows an error and submits nothing.

**Swiss ids (`CHE` + 9 digits) - the federal UID register.** eVatR
covers EU member states only (VIES likewise - Switzerland is not in the
EU). CHE ids are checked against the BFS UID register's public SOAP
operation `ValidateVatNumber` (www.uid-wse.admin.ch, free, no key,
CORS-open - verified 2026-12-03), again from the browser. It answers
one boolean - active Swiss VAT (MWST) number or not - and compares no
name/address: the best outcome is **valid**, never "verified"; `false`
is **failed**; a SOAP fault (e.g. `Data_validation_failed`) is no
verdict and stores nothing. The register input is `CHE` + 9 digits
(the stored canonical form may carry a MWST/TVA/IVA suffix). A Swiss
verdict has no § 6a / § 18e meaning - it documents the client's
business/VAT status (useful as § 3a Abs. 2 B2B evidence). The register
is due to be replaced from 2028; the URL is `UID_CH_URL` in app.js.

Which register applies is decided by the id's prefix: EU member states
except DE (Greece `EL`, Northern Ireland `XI`) -> eVatR; `CHE` -> UID
register; anything else (DE, non-EU) -> no check offered.

Constraints and semantics:

- eVatR confirms **foreign EU ids only** and requires the requester's
  own German USt-IdNr - both are guarded before any request is sent
  (the Swiss register needs neither).
- The check runs ONLY on button press, never implicitly, and the
  request originates in the browser - the IMS server needs no internet
  access for it.
- Editing any attested field (VAT id, names, entity, address) voids
  the stored verification; unrelated edits keep it.
- The status is **advisory bookkeeping**: issuing does not require or
  consult it (reverse-charge enforcement remains § 3.1/3.2 - presence
  and format of identifiers, not register confirmation).

### 2.2b Taxation basis (`users.taxation_basis`, § 16 / § 20 UStG)

"issued" (Soll, § 16 - default) or "paid" (Ist, § 20). Models the
user's ACTUAL, Finanzamt-sanctioned status - IMS follows it, it cannot
grant it (the settings hint says so). Decides which date places an
invoice in a BUSINESS year for the year exports (ZIP, print) and the
revenue summary: issue date vs payment date. It never affects
numbering (sequences are claimed at issue, per business year, always),
document content, or the VAT figures on any document. Frozen while the
business year is active - a mid-year switch would tear the year's
exports in two; § 20 permissions take effect at year boundaries anyway.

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

1. `user.set_up` (else `PluginError` -> 409: profile incomplete)
2. template exists and is available to the user (else 409; the API view
   pre-checks and answers 422 "unknown template")
3. number generator exists/available (else 409)
4. `_check_vat_consistency` (§ 3.1)
5. `_check_template_capabilities` (§ 3.3)
6. `resolve_tax_ids` (§ 3.2)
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

### 3.2 Identifier resolution (`resolve_tax_ids`)

**Exactly one issuer identifier appears per invoice** ("oder" in § 14
Abs. 4 Nr. 2 and § 34a). Resolution order:

1. `requires_vat_ids` treatments: **no choice** - the pair
   `issuer_vat_id` + `customer_vat_id` (§ 14a). The chain below does
   not apply.
2. `vat_id` if set (privacy-preferred).
3. `ku_id` if set **and** treatment is `small_business` (§ 34a is its
   only legal basis). For any other treatment the chain skips it.
4. `tax_number` if set.
5. Nothing usable -> 422 on `vat_treatment` (e.g. a profile whose only
   identifier is a KU-IdNr attempting a `standard` invoice).

### 3.3 Template capabilities (`_check_template_capabilities`)

Templates declare `features` (see TEMPLATES.md); declarations are **load-bearing**:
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
client first). They do NOT copy prose: the rendered
reference to the original invoice imports its supply description per
§ 31 Abs. 5 UStDV, copied footer prose requesting payment would be
misleading, and salutation/valediction read oddly on a purely
informative document. Items, service period, signature and the
treatment notice are kept. The cancellation form may add
fresh prose: the cancel endpoint accepts a whitelist of the five
prose fields and rejects anything else - amounts, treatment and
parties always derive from the original by construction. Periodic issuance copies
the treatment from the template invoice and validates likewise.

---

## 4. Wording (l10n catalogs)

All language-specific document strings live in
`src/ims/data/l10n/<language>.json` - **never in Python code, no
language conditionals in code**. Lookup (`src/ims/l10n.py`) falls back
full locale -> language -> English; adding a language = adding a file.
Selected by the **user's invoice locale** (`users.locale_invoices`),
escaped by the active renderer (LaTeX or HTML escaping; none for plain
text).

Keys relevant to VAT:

- `vat_notice.<treatment id>` - the mandatory notice; `standard` has
  none (key absent -> empty string). Current wording (de): § 19 notice
  for `small_business`, "Die Leistung ist umsatzsteuerfrei." for
  `exempt` (DESIGN NOTE: § 14 Abs. 4 Nr. 8 requires a hint that an
  exemption applies; naming the concrete reason - "steuerfrei nach
  § 4 Nr. 21 UStG" - is administrative practice (UStAE 14.6) and best
  added via the footer prose or a preset until a dedicated reason field
  exists), "Die Leistung ist im Inland nicht steuerbar (Leistungsort:
  Sitz des Leistungsempfängers)." for `non_taxable_abroad` (kept free
  of statute citations on purpose - none are prescribed), and
  "Steuerschuldnerschaft des Leistungsempfängers
  (Reverse-Charge-Verfahren)." for `reverse_charge`.
- `tax_id_label.<kind>` - labels for the identifier kinds
  (`tax_number`, `vat_id`, `ku_id`, `issuer_vat_id`,
  `customer_vat_id`). Labels only - values are never embedded into
  catalog strings.

---

## 5. Frontend (mirror, not authority)

Everything the invoice form and settings page do around VAT (treatment
select filtered by issuer type, template select filtered by declared
treatments, VAT inputs hidden for no-VAT treatments, rate clearing on
treatment switch, the client-missing-VAT-ID warning, the identifier
fieldset flow) is UX convenience; the backend re-checks all of it. The
net/gross entry mode is a frontend-only interpretation of typed numbers
and never reaches the backend - see ARCHITECTURE.md "Net/gross entry
mode". The treatment travels as `vat_treatment`; `GET /api/refdata`
exposes the treatments with their flags so the frontend never hardcodes
them.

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

Like the rest of the web interface, the dialog's strings come from the
UI catalogs (English and German; see "UI language" in ARCHITECTURE.md),
not from the document catalogs of § 4.

---

## 6. Statute-backed print obligations

What a rendered document MUST state by law. The render-context
mechanics (field names, formatting, escaping, labels) are TEMPLATES.md
business; this section owns only the obligations themselves. A template
declaring a treatment in `features.vat_treatments` must print:

- **The treatment's mandatory notice** (`invoice.vat_notice`): § 19
  hint for small business, exemption note for § 4, the PRESCRIBED
  "Steuerschuldnerschaft des Leistungsempfängers" for reverse charge
  (§ 14a Abs. 5 - literal wording, never reworded), the
  place-of-supply note for non-taxable-abroad. Catalog keys
  `vat_notice.*` (§ 4 above).
- **The cancellation reference** (`invoice.labels.cancellation`,
  formatted with the original's number and date): § 31 Abs. 5 UStDV -
  the specific, unambiguous reference is what lets a cancellation omit
  the original's content. When rewording the catalog entry, the
  `{number}` placeholder must stay; dropping it would remove the
  legally required reference.
- **Exactly one issuer identifier** (§ 14 Abs. 4 Nr. 2 UStG / § 34a
  UStDV: Steuernummer OR USt-IdNr OR, on small-business invoices,
  KU-IdNr) - `invoice.issuer_tax_id`, resolved per § 3.2. Under
  reverse charge additionally the CUSTOMER's USt-IdNr
  (`invoice.customer_tax_id`, § 14a Abs. 1/5) - the pair, both parties.
  Templates must never print the raw profile identifier fields as a
  set; the exactly-one rule is asserted on rendered output.
- **The per-rate VAT breakdown** when items carry different rates
  (§ 14 Abs. 4 Nr. 7/8: Entgelt, Steuersatz, Steuerbetrag per rate) -
  `invoice.vat_groups`; declared via `features.vat_breakdown_multi_rate`.
- **Net, VAT and gross amounts** that sum exactly (additive derivation;
  arithmetic contract in TEMPLATES.md).

Which templates exist and what each declares is registry information -
see TEMPLATES.md. The obligations above apply to every template
regardless.

### Where the wording lives

The VAT-relevant strings (notices, identifier labels, generic document
labels) are layer 1 of the string-ownership model (TEMPLATES.md,
"String ownership") - core l10n catalogs, selected by the invoice
locale. Template language declarations (`features["languages"]`) are
enforced like every other capability.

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

## 7a. E-invoices (ZUGFeRD XRECHNUNG profile): VAT category mapping

Verified 2026-07-13. With `user.einvoice` on, every issued invoice is a
hybrid: the template's PDF/A-3 with an XRechnung-conformant EN 16931
CII XML embedded (`services/einvoice.py`; § 14 Abs. 1 UStG defines the
e-invoice, https://www.gesetze-im-internet.de/ustg_1980/__14.html; the
XRechnung CIUS is a restriction of EN 16931, so conformance implies
EN 16931 conformance). The XML mirrors the STORED invoice - amounts,
signs and wording never diverge from the printed document.

Treatment -> UNTDID 5305 VAT category (BT-151/BT-118), with the SAME
catalog notice the paper document prints as the exemption reason
(BT-120):

| treatment | category | rate | exemption reason |
|---|---|---|---|
| standard | S | per line | - |
| small_business | E | 0 | `vat_notice.small_business` (§ 19 UStG) |
| exempt | E | 0 | `vat_notice.exempt` |
| reverse_charge | AE | 0 | `vat_notice.reverse_charge` (§ 13b UStG / Art. 196) |
| non_taxable_abroad | O | none (BR-O-5) | `vat_notice.non_taxable_abroad` |

Category O invoices carry NO VAT identifiers (BR-O-2..4): the seller is
identified by the Steuernummer (scheme FC) alone.

Document type codes: 380 (invoice), and 384 with negative amounts plus a
BG-3 preceding-invoice reference for Stornorechnungen - not 381: credit
notes demand positive amounts and would contradict the printed PDF
inside the same hybrid.

Lines: a one-sum invoice emits one synthetic line - quantity 1, unit LS
("lump sum"), name = `invoices.amount_desc` (BT-153). Unstated item
units default to C62. The line name must identify the supply (§ 1
above, Nr. 5): a generic constant would validate against BR-25 (any
non-empty name) but fail Nr. 5, so the field has no canned prefill. The
same entry is available to prose as `::amount_desc::`, and the shipped
one-sum body default prints it - the supply description on paper (§ 14
Abs. 4 Nr. 5) and the XML line name come from ONE entry and cannot
diverge.

Requiredness beyond § 14 Abs. 4 - client e-mail (BT-49), buyer
reference (BT-10), the seller's phone number and IBAN, a named line, a
due date or payment terms - comes from the XRechnung CIUS (BR-DE
rules), not from VAT law. What IMS requires, where it is enforced and
how the buyer reference and the order number (BT-13) are handled:
ARCHITECTURE.md, "E-invoices". One legal point belongs here: BR-DE-15
only demands a NON-EMPTY BT-10, and a missing BT-10 is a business-rule
error without VAT consequence (BMF 15.10.2025, Rn. 6b, 35a) - the basis
for IMS prefilling "-" where a client has no reference (which is not a
Leitweg-ID, see 7b).

## 7b. E-invoice delivery: which part satisfies what

Verified 2026-12-05 against the primary sources below. The e-mail
dialog lets the sender pick the hybrid PDF and/or the bare XML; its
tooltips (`email.attach_document_hint`, `email.attach_xml_hint`,
`email.attachments_hint`) state the following, and only this:

- **Both parts are e-invoices for domestic B2B.** § 14 Abs. 1 Satz 6
  Nr. 1 UStG requires a structured format conforming to EN 16931
  (https://www.gesetze-im-internet.de/ustg_1980/__14.html). Per BMF
  15.10.2025 (III C 2 - S 7287-a/00019/007/243, BStBl I S. 1806;
  UStAE 14.1 Abs. 12-14) XRechnung conforms, and the hybrid ZUGFeRD
  from version 2.0.1 - except the profiles MINIMUM and BASIC-WL -
  falls under the admissible formats. In a hybrid the structured part
  is authoritative; on deviations it prevails over the image part.
  E-mail is an admissible transmission route (UStAE 14.1 Abs. 4).
- **Sending both is not a second invoice.** Transmitting the file of
  an e-invoice several times is harmless as long as it is the same
  invoice as a content-identical copy (UStAE 14c.1 Abs. 4 Satz 7, same
  BMF letter); our hybrid's image part is rendered from the same
  stored invoice as the XML (section 7a), so it is such a copy
  (UStAE 14c.1 Abs. 4a).
- **Public authorities (B2G)** follow their own rules alongside the
  UStG; the stricter one applies (BMF 15.10.2026, III C 5 -
  S 7287-a/00019/021/017, Rn. 24-25). Federal: XRechnung in its
  current version is the default standard, other EN 16931 standards
  are allowed (§ 4 Abs. 1 ERechV,
  https://www.gesetze-im-internet.de/erechv/__4.html); transmission
  only through the federal administration portal after registering
  (§ 4 Abs. 3 ERechV); a Leitweg-ID is mandatory (§ 5 Abs. 1 Nr. 1
  ERechV) - our "-" placeholder (section 7a) is not one.
- **Federal portal OZG-RE:**
  ZUGFeRD XRECHNUNG is accepted only as a bare XML file, not as a
  hybrid PDF
  (https://e-rechnung-bund.de/en/new-zugferd-profile-can-be-used-for-sending-xrechnung-invoices).
  By e-mail: one e-invoice per message, sent to the account's own
  OZG-RE address; any attachment that is not a structured e-invoice
  data set gets the whole e-mail rejected; subject and text are
  discarded (https://e-rechnung-bund.de/en/transmission-methods/email).
  Hence for federal recipients: XML only.
- State (Länder) authorities run their own platforms and rules; the
  tooltip says so and claims nothing further.

The format versions named in the tooltips (ZUGFeRD 2.3, XRechnung 3.0)
are the ones `services/einvoice.py` produces; a test ties the
XRechnung version to `GUIDELINE_URN`. Conformance itself rests on the
manual KoSIT/veraPDF acceptance step (DEVELOPMENT.md).

## 7c. Numbering, retention and immutability of issued invoices

Verified 2026-12-06 against the sources in § 1. The mechanics are
specified in ARCHITECTURE.md ("Numbering and transactional integrity",
"Invoice lifecycle"); this section states what the law asks and where
IMS goes beyond it.

**Numbering.** § 14 Abs. 4 Nr. 4 UStG asks for a consecutive number
from one or more number series, assigned once. IMS runs one series per
user and business year - a new series each year is covered by "one or
more number series" - and claims each number inside the transaction
that issues the invoice; number generators (TEMPLATES.md) only shape
the printed string. Two properties are **design decisions, not
statute**:

- *Gap-free*: the statute's wording demands consecutive and unique
  numbers, not an unbroken series, and the GoBD do not mention invoice
  numbers. IMS guarantees an unbroken series anyway, so that the
  completeness of the issued invoices (GoBD Rz. 36) can be shown from
  the numbers alone.
- *Nothing consumes a number but an issued invoice*: every check runs
  before the claim, and a failure after it rolls the claim back.

**Retention.** § 14b Abs. 1 UStG: a copy of every issued invoice, kept
eight years, authentic, intact and legible throughout. IMS stores the
issued DOCUMENT itself with the invoice - the rendered file, for
e-invoices including the XML - and serves that stored file ever after;
it is never rendered again from current client or profile data. This
is the situation GoBD Rz. 59, Beispiel 4 describes. IMS does not
enforce a retention period and is not an archive: keeping the database
and its backups for the required time is the operator's task, and the
per-year ZIP export hands out the stored originals.

**Immutability.** § 146 Abs. 4 AO, GoBD Rz. 58, 107 and 108 and the
integrity requirement of § 14 Abs. 3 UStG: an issued invoice is not
changed. In IMS an issued invoice is immutable; it is corrected by a
cancellation - a document of its own that references the original
(§ 31 Abs. 5 UStDV; tax effect § 17 UStG) - followed by a new invoice.
What stays editable after issue never appears on the document: the
payment date, the reminder schedule and the internal note.

One path is NOT traceable, by design decision: the invoice holding the
highest number of the current business year may be deleted or
re-issued under the same number, which removes or replaces the stored
document. It exists for slips noticed before the invoice went
anywhere. Once an invoice was sent, handed over or booked, using this
path removes the copy § 14b requires to be kept and changes a record
without trace; the cancellation is then the lawful instrument. IMS
cannot know whether an invoice has left, so it warns before both
actions (UI strings `confirm.delete_invoice`, `confirm.reissue`,
`invoice.edit_banner_2`) and leaves the decision to the user.

---

## 8. Extending

**Adding a treatment** (e.g. `intra_community_supply`, `export`):

1. Check the statute; note it in § 1 above.
2. Add the entry to `refdata.VAT_TREATMENTS` (flags only).
3. Add `vat_notice.<id>` to every l10n catalog.
4. Extend `_check_vat_consistency` / `resolve_tax_ids` if the
   treatment carries requirements the flags cannot express.
5. Declare it in the `features.vat_treatments` of templates that can
   render it (TEMPLATES.md).
6. Add tests (rendered-output assertions included).
7. **Update this document.**

**Adding a language**: add `data/l10n/<language>.json` with all
`vat_notice.*` and `tax_id_label.*` keys. Legal wording should be
reviewed by a competent speaker - these are statements with legal effect.

**Out of scope (deliberate)**: mixed treatments on one invoice,
Kleinbetragsrechnungen (§ 33 UStDV), advance-payment and final invoices
(§ 14 Abs. 5 UStG), OSS/destination-country VAT, W-IdNr as identifier
(not yet lawful for § 14), non-German issuer law.
