"""E-invoice generation: ZUGFeRD 2.3 / Factur-X, profile XRECHNUNG.

One deliberate target (decision 2026-07-13): a HYBRID document - the
template pipeline's PDF/A-3 with an XRechnung-conformant EN 16931 CII
XML embedded (`xrechnung.xml`, AFRelationship /Alternative). Because
the XRechnung CIUS is a pure restriction of EN 16931, the result is
EN 16931-conformant by construction and fulfils the German B2B
e-invoicing requirement (§ 14 UStG). B2G portals that insist on naked
XML get it via the stored copy (invoices.einvoice, download endpoint).

The XML mirrors the STORED invoice exactly - same amounts, same signs
(cancellations: type 384, negative amounts, BG-3 reference to the
original), so the visual and structured parts of the hybrid can never
contradict each other. VAT category mapping: VAT.md.
"""

import io
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from .. import l10n
from ..models import Client, Invoice, User
from ..plugins.invoice_templates._prose import TAGS_PLAIN, prose_markup

# BT-24: pinned XRechnung CIUS release (KoSIT; bump per DEVELOPMENT.md
# maintenance item when KoSIT retires the version)
GUIDELINE_URN = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
# BT-23 default business process (Peppol billing, XRechnung's default)
BUSINESS_PROCESS = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
ATTACHMENT_NAME = "xrechnung.xml"
# synthetic line for one-sum invoices: quantity 1, unit "lump sum"
LUMP_SUM_UNIT = "LS"
DEFAULT_UNIT = "C62"  # "one" - unstated units on item lines

TWO = Decimal("0.01")


class EInvoiceError(Exception):
    """A document cannot be expressed as a conformant e-invoice."""


def _money(value) -> str:
    return str(Decimal(value).quantize(TWO))


def _plain(text: str) -> str:
    """Prose as plain text for the XML: the inline formatting markers
    (**bold**, *italic*, ++underline++, `mono`, [x]{.large},
    [x]{.small}, ->centered<-) are dropped exactly as
    the plain-text template drops them, backslash-escapes resolve. The
    XML is built from the STORED values, never from template output, so
    no LaTeX/HTML markup can reach it; el() XML-escapes the result."""
    return prose_markup(text, lambda s: s, TAGS_PLAIN)


def _date102(value) -> str:
    d = value.date() if hasattr(value, "date") else value
    return f"{d:%Y%m%d}"


def _vat_category(treatment: str, locale) -> tuple[str, Decimal | None, str | None]:
    """(category code, forced rate, exemption reason) per VAT treatment.
    `standard` keeps the per-line rates; the reason texts are the SAME
    catalog notices the printed document carries (VAT.md)."""

    def notice(key):
        return l10n.document_string(f"vat_notice.{key}", locale)

    return {
        "standard": ("S", None, None),
        "small_business": ("E", Decimal(0), notice("small_business")),
        "exempt": ("E", Decimal(0), notice("exempt")),
        "reverse_charge": ("AE", Decimal(0), notice("reverse_charge")),
        # BR-O-5: no rate on "not subject to VAT" lines/groups
        "non_taxable_abroad": ("O", None, notice("non_taxable_abroad")),
    }[treatment]


def build_xml(user: User, client: Client, invoice: Invoice) -> bytes:
    """The XRechnung-conformant CII XML for an ISSUED invoice (number,
    dates and amounts frozen). Raises EInvoiceError when the document
    cannot be expressed conformantly - the pipeline checks the common
    causes beforehand and 422s with friendlier messages."""
    treatment = invoice.vat_treatment or "standard"
    locale = user.locale_invoices or "en"
    category, forced_rate, reason = _vat_category(treatment, locale)
    e = escape

    def el(tag, text, *attrs):
        a = "".join(f' {k}="{e(str(v))}"' for k, v in attrs)
        return f"<{tag}{a}>{e(str(text))}</{tag}>"

    # ---- lines --------------------------------------------------------
    lines = []
    if invoice.items:
        for item in invoice.items:
            rate = forced_rate if forced_rate is not None else (item.vat_perc or Decimal(0))
            lines.append({
                "id": item.pos,
                "name": item.desc,
                "qty": str(item.quantity if item.quantity is not None else 1),
                "unit": item.unit or DEFAULT_UNIT,
                "unit_price": _money(item.amount),
                "total": _money(item.line_total),
                "rate": rate,
            })
    else:
        if not invoice.amount_desc:
            raise EInvoiceError("one-sum invoice without a line description")
        lines.append({
            "id": 1,
            "name": invoice.amount_desc,
            "qty": "1",
            "unit": LUMP_SUM_UNIT,
            "unit_price": _money(invoice.amount),
            "total": _money(invoice.amount),
            "rate": forced_rate if forced_rate is not None else (invoice.vat_perc or Decimal(0)),
        })

    # ---- VAT breakdown (one group per rate) ----------------------------
    groups: dict[Decimal, dict] = {}
    for line in lines:
        g = groups.setdefault(line["rate"], {"basis": Decimal(0), "tax": Decimal(0)})
        g["basis"] += Decimal(line["total"])
    for rate, g in groups.items():
        if category == "S" and rate:
            g["tax"] = (g["basis"] * rate / 100).quantize(TWO)

    tax_total = sum((g["tax"] for g in groups.values()), Decimal(0))

    # ---- assemble ------------------------------------------------------
    x = []
    x.append('<?xml version="1.0" encoding="UTF-8"?>')
    x.append(
        '<rsm:CrossIndustryInvoice'
        ' xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"'
        ' xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"'
        ' xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">'
    )
    x.append("<rsm:ExchangedDocumentContext>")
    x.append("<ram:BusinessProcessSpecifiedDocumentContextParameter>")
    x.append(el("ram:ID", BUSINESS_PROCESS))
    x.append("</ram:BusinessProcessSpecifiedDocumentContextParameter>")
    x.append("<ram:GuidelineSpecifiedDocumentContextParameter>")
    x.append(el("ram:ID", GUIDELINE_URN))
    x.append("</ram:GuidelineSpecifiedDocumentContextParameter>")
    x.append("</rsm:ExchangedDocumentContext>")

    x.append("<rsm:ExchangedDocument>")
    x.append(el("ram:ID", invoice.number))
    # 380 invoice; 384 corrected invoice = the Stornorechnung with its
    # negative amounts as stored (decision 2026-07-13; 381 credit notes
    # would demand positive amounts and contradict the printed PDF)
    x.append(el("ram:TypeCode", "384" if invoice.cancels_id else "380"))
    x.append("<ram:IssueDateTime>")
    x.append(el("udt:DateTimeString", _date102(invoice.date_issued), ("format", "102")))
    x.append("</ram:IssueDateTime>")
    x.append("</rsm:ExchangedDocument>")

    x.append("<rsm:SupplyChainTradeTransaction>")
    for line in lines:
        x.append("<ram:IncludedSupplyChainTradeLineItem>")
        x.append("<ram:AssociatedDocumentLineDocument>")
        x.append(el("ram:LineID", line["id"]))
        x.append("</ram:AssociatedDocumentLineDocument>")
        x.append("<ram:SpecifiedTradeProduct>")
        x.append(el("ram:Name", line["name"]))
        x.append("</ram:SpecifiedTradeProduct>")
        x.append("<ram:SpecifiedLineTradeAgreement>")
        x.append("<ram:NetPriceProductTradePrice>")
        x.append(el("ram:ChargeAmount", line["unit_price"]))
        x.append("</ram:NetPriceProductTradePrice>")
        x.append("</ram:SpecifiedLineTradeAgreement>")
        x.append("<ram:SpecifiedLineTradeDelivery>")
        x.append(el("ram:BilledQuantity", line["qty"], ("unitCode", line["unit"])))
        x.append("</ram:SpecifiedLineTradeDelivery>")
        x.append("<ram:SpecifiedLineTradeSettlement>")
        x.append("<ram:ApplicableTradeTax>")
        x.append(el("ram:TypeCode", "VAT"))
        x.append(el("ram:CategoryCode", category))
        if category != "O":
            x.append(el("ram:RateApplicablePercent", str(line["rate"])))
        x.append("</ram:ApplicableTradeTax>")
        x.append("<ram:SpecifiedTradeSettlementLineMonetarySummation>")
        x.append(el("ram:LineTotalAmount", line["total"]))
        x.append("</ram:SpecifiedTradeSettlementLineMonetarySummation>")
        x.append("</ram:SpecifiedLineTradeSettlement>")
        x.append("</ram:IncludedSupplyChainTradeLineItem>")

    # ---- agreement (parties) -------------------------------------------
    x.append("<ram:ApplicableHeaderTradeAgreement>")
    x.append(el("ram:BuyerReference", invoice.buyer_reference or ""))
    x.append("<ram:SellerTradeParty>")
    x.append(el("ram:Name", user.name_full))
    x.append("<ram:DefinedTradeContact>")
    x.append(el("ram:PersonName", user.name_full))
    x.append("<ram:TelephoneUniversalCommunication>")
    x.append(el("ram:CompleteNumber", user.phone or user.mobile or ""))
    x.append("</ram:TelephoneUniversalCommunication>")
    x.append("<ram:EmailURIUniversalCommunication>")
    x.append(el("ram:URIID", user.email or ""))
    x.append("</ram:EmailURIUniversalCommunication>")
    x.append("</ram:DefinedTradeContact>")
    x.append("<ram:PostalTradeAddress>")
    x.append(el("ram:PostcodeCode", user.zip_code or ""))
    x.append(el("ram:LineOne", f"{user.street} {user.house_nr}"))
    x.append(el("ram:CityName", user.city or ""))
    x.append(el("ram:CountryID", user.country_id or "DE"))
    x.append("</ram:PostalTradeAddress>")
    x.append("<ram:URIUniversalCommunication>")
    x.append(el("ram:URIID", user.email or "", ("schemeID", "EM")))
    x.append("</ram:URIUniversalCommunication>")
    # BR-O-2..4: a "not subject to VAT" invoice must not carry VAT
    # identifiers - the Steuernummer (FC) still identifies the seller
    if user.tax_number:
        x.append('<ram:SpecifiedTaxRegistration>')
        x.append(el("ram:ID", user.tax_number, ("schemeID", "FC")))
        x.append("</ram:SpecifiedTaxRegistration>")
    if user.vat_id and category != "O":
        x.append('<ram:SpecifiedTaxRegistration>')
        x.append(el("ram:ID", user.vat_id, ("schemeID", "VA")))
        x.append("</ram:SpecifiedTaxRegistration>")
    x.append("</ram:SellerTradeParty>")
    x.append("<ram:BuyerTradeParty>")
    x.append(el("ram:Name", client.name_full))
    x.append("<ram:PostalTradeAddress>")
    x.append(el("ram:PostcodeCode", client.zip_code or ""))
    x.append(el("ram:LineOne", f"{client.street} {client.house_nr}"))
    x.append(el("ram:CityName", client.city or ""))
    x.append(el("ram:CountryID", client.country_id or ""))
    x.append("</ram:PostalTradeAddress>")
    x.append("<ram:URIUniversalCommunication>")
    x.append(el("ram:URIID", client.email or "", ("schemeID", "EM")))
    x.append("</ram:URIUniversalCommunication>")
    if client.vat_id and category != "O":
        x.append('<ram:SpecifiedTaxRegistration>')
        x.append(el("ram:ID", client.vat_id, ("schemeID", "VA")))
        x.append("</ram:SpecifiedTaxRegistration>")
    x.append("</ram:BuyerTradeParty>")
    if invoice.order_reference:  # BT-13, after the parties (CII order)
        x.append("<ram:BuyerOrderReferencedDocument>")
        x.append(el("ram:IssuerAssignedID", invoice.order_reference))
        x.append("</ram:BuyerOrderReferencedDocument>")
    x.append("</ram:ApplicableHeaderTradeAgreement>")

    x.append("<ram:ApplicableHeaderTradeDelivery/>")

    # ---- settlement ----------------------------------------------------
    x.append("<ram:ApplicableHeaderTradeSettlement>")
    x.append(el("ram:InvoiceCurrencyCode", user.currency or "EUR"))
    x.append("<ram:SpecifiedTradeSettlementPaymentMeans>")
    x.append(el("ram:TypeCode", "58"))  # SEPA credit transfer
    x.append("<ram:PayeePartyCreditorFinancialAccount>")
    x.append(el("ram:IBANID", (user.iban or "").replace(" ", "")))
    x.append("</ram:PayeePartyCreditorFinancialAccount>")
    x.append("</ram:SpecifiedTradeSettlementPaymentMeans>")
    for rate in sorted(groups):
        g = groups[rate]
        x.append("<ram:ApplicableTradeTax>")
        x.append(el("ram:CalculatedAmount", _money(g["tax"])))
        x.append(el("ram:TypeCode", "VAT"))
        if reason:
            x.append(el("ram:ExemptionReason", reason))
        x.append(el("ram:BasisAmount", _money(g["basis"])))
        x.append(el("ram:CategoryCode", category))
        if category != "O":
            x.append(el("ram:RateApplicablePercent", str(rate)))
        x.append("</ram:ApplicableTradeTax>")
    if invoice.date_service_start and invoice.date_service_end:
        x.append("<ram:BillingSpecifiedPeriod>")
        x.append("<ram:StartDateTime>")
        x.append(el("udt:DateTimeString", _date102(invoice.date_service_start), ("format", "102")))
        x.append("</ram:StartDateTime>")
        x.append("<ram:EndDateTime>")
        x.append(el("udt:DateTimeString", _date102(invoice.date_service_end), ("format", "102")))
        x.append("</ram:EndDateTime>")
        x.append("</ram:BillingSpecifiedPeriod>")
    # BR-CO-25: a positive payable amount needs a due date or payment
    # terms; the pipeline guarantees one of them exists
    if invoice.payment_terms or invoice.date_due:
        x.append("<ram:SpecifiedTradePaymentTerms>")
        if invoice.payment_terms:
            # BT-20 is the only prose field in the XML; item names
            # (BT-153) are not formatted by any template, so they stay
            # verbatim - identical to what the PDF prints
            x.append(el("ram:Description", _plain(invoice.payment_terms)))
        if invoice.date_due:
            x.append("<ram:DueDateDateTime>")
            x.append(el("udt:DateTimeString", _date102(invoice.date_due), ("format", "102")))
            x.append("</ram:DueDateDateTime>")
        x.append("</ram:SpecifiedTradePaymentTerms>")
    x.append("<ram:SpecifiedTradeSettlementHeaderMonetarySummation>")
    x.append(el("ram:LineTotalAmount", _money(invoice.amount)))
    x.append(el("ram:TaxBasisTotalAmount", _money(invoice.amount)))
    x.append(el("ram:TaxTotalAmount", _money(tax_total), ("currencyID", user.currency or "EUR")))
    x.append(el("ram:GrandTotalAmount", _money(invoice.amount_gross)))
    x.append(el("ram:DuePayableAmount", _money(invoice.amount_gross)))
    x.append("</ram:SpecifiedTradeSettlementHeaderMonetarySummation>")
    # BG-3: the cancelled original (number + date), machine-readable
    if invoice.cancels_id and invoice.cancels:
        x.append("<ram:InvoiceReferencedDocument>")
        x.append(el("ram:IssuerAssignedID", invoice.cancels.number))
        x.append("<ram:FormattedIssueDateTime>")
        x.append(
            f'<qdt:DateTimeString xmlns:qdt="urn:un:unece:uncefact:data:'
            f'standard:QualifiedDataType:100" format="102">'
            f"{_date102(invoice.cancels.date_issued)}</qdt:DateTimeString>"
        )
        x.append("</ram:FormattedIssueDateTime>")
        x.append("</ram:InvoiceReferencedDocument>")
    x.append("</ram:ApplicableHeaderTradeSettlement>")
    x.append("</rsm:SupplyChainTradeTransaction>")
    x.append("</rsm:CrossIndustryInvoice>")
    return "\n".join(x).encode("utf-8")


# ---- hybrid assembly ----------------------------------------------------

_FACTURX_XMP = """<rdf:Description rdf:about="" xmlns:pdfaExtension="http://www.aiim.org/pdfa/ns/extension/" xmlns:pdfaSchema="http://www.aiim.org/pdfa/ns/schema#" xmlns:pdfaProperty="http://www.aiim.org/pdfa/ns/property#">
  <pdfaExtension:schemas>
    <rdf:Bag>
      <rdf:li rdf:parseType="Resource">
        <pdfaSchema:schema>Factur-X PDFA Extension Schema</pdfaSchema:schema>
        <pdfaSchema:namespaceURI>urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#</pdfaSchema:namespaceURI>
        <pdfaSchema:prefix>fx</pdfaSchema:prefix>
        <pdfaSchema:property>
          <rdf:Seq>
            <rdf:li rdf:parseType="Resource">
              <pdfaProperty:name>DocumentFileName</pdfaProperty:name>
              <pdfaProperty:valueType>Text</pdfaProperty:valueType>
              <pdfaProperty:category>external</pdfaProperty:category>
              <pdfaProperty:description>name of the embedded XML invoice file</pdfaProperty:description>
            </rdf:li>
            <rdf:li rdf:parseType="Resource">
              <pdfaProperty:name>DocumentType</pdfaProperty:name>
              <pdfaProperty:valueType>Text</pdfaProperty:valueType>
              <pdfaProperty:category>external</pdfaProperty:category>
              <pdfaProperty:description>INVOICE</pdfaProperty:description>
            </rdf:li>
            <rdf:li rdf:parseType="Resource">
              <pdfaProperty:name>Version</pdfaProperty:name>
              <pdfaProperty:valueType>Text</pdfaProperty:valueType>
              <pdfaProperty:category>external</pdfaProperty:category>
              <pdfaProperty:description>version of the Factur-X XML schema</pdfaProperty:description>
            </rdf:li>
            <rdf:li rdf:parseType="Resource">
              <pdfaProperty:name>ConformanceLevel</pdfaProperty:name>
              <pdfaProperty:valueType>Text</pdfaProperty:valueType>
              <pdfaProperty:category>external</pdfaProperty:category>
              <pdfaProperty:description>conformance level of the embedded XML invoice file</pdfaProperty:description>
            </rdf:li>
          </rdf:Seq>
        </pdfaSchema:property>
      </rdf:li>
    </rdf:Bag>
  </pdfaExtension:schemas>
</rdf:Description>
<rdf:Description rdf:about="" xmlns:fx="urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#">
  <fx:DocumentType>INVOICE</fx:DocumentType>
  <fx:DocumentFileName>{filename}</fx:DocumentFileName>
  <fx:Version>1.0</fx:Version>
  <fx:ConformanceLevel>XRECHNUNG</fx:ConformanceLevel>
</rdf:Description>
"""


def embed_xml(pdf_bytes: bytes, xml_bytes: bytes) -> bytes:
    """Attach the CII XML to the template's PDF/A-3 and declare it the
    Factur-X way: filespec with AFRelationship /Alternative, document
    /AF array, and the Factur-X XMP extension schema merged into the
    XMP the pdfx package produced (whose PDF/A identification must
    survive untouched)."""
    import pikepdf

    with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
        spec = pikepdf.AttachedFileSpec(
            pdf, xml_bytes,
            mime_type="text/xml",
            description="XRechnung/EN 16931 invoice data (ZUGFeRD)",
        )
        pdf.attachments[ATTACHMENT_NAME] = spec
        spec.obj.AFRelationship = pikepdf.Name("/Alternative")
        pdf.Root.AF = pdf.make_indirect(pikepdf.Array([spec.obj]))

        # merge the Factur-X declarations into the existing XMP; string
        # surgery on purpose - the nested pdfaExtension structure is not
        # expressible through simple key/value metadata APIs
        xmp = pdf.Root.Metadata.read_bytes().decode("utf-8")
        addition = _FACTURX_XMP.format(filename=ATTACHMENT_NAME)
        closing = xmp.rindex("</rdf:RDF>")
        xmp = xmp[:closing] + addition + xmp[closing:]
        meta = pdf.make_stream(xmp.encode("utf-8"))
        meta.Type = pikepdf.Name("/Metadata")
        meta.Subtype = pikepdf.Name("/XML")
        pdf.Root.Metadata = meta

        out = io.BytesIO()
        # qpdf keeps /Metadata streams uncompressed (a PDF/A requirement)
        pdf.save(out)
        return out.getvalue()
