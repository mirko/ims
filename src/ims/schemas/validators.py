from marshmallow import ValidationError


def member_of(container_getter, label: str):
    """Validator factory: value must be a key of the (lazily loaded)
    container. marshmallow 4 no longer supports validators that merely
    return False - they must raise."""

    def _validate(value):
        if value not in container_getter():
            raise ValidationError(f"Unknown {label}: {value!r}")

    return _validate


def normalized_iban(value: str) -> str:
    """Uppercased, space-free IBAN; raises unless the ISO 13616 mod-97
    checksum holds - catches virtually every typo, which no bank
    directory dropdown could."""
    import re

    v = value.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", v):
        raise ValidationError("Not a valid IBAN")
    digits = "".join(str(int(c, 36)) for c in v[4:] + v[:4])
    if int(digits) % 97 != 1:
        raise ValidationError("IBAN checksum failed - please re-check")
    return v


def normalized_bic(value: str) -> str:
    import re

    v = value.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", v):
        raise ValidationError("Not a valid BIC")
    return v


def normalized_vat_id(value):
    """Canonical VAT identifier: separators of any kind (spaces, dots,
    hyphens, slashes) dropped, upper-cased - "fr 40 303.265.045" ->
    "FR40303265045", "CHE-123.456.789 MWST" -> "CHE123456789MWST". The
    stored form is what the BZSt check, the e-invoice XML and the printed
    documents use, so it must not depend on how it was typed. Only for
    vat_id fields: the Steuernummer and the KU-IdNr carry meaningful
    separators. Blank after stripping -> None (no identifier)."""
    import re

    if not isinstance(value, str):
        return value
    canonical = re.sub(r"[^0-9A-Za-z]", "", value).upper()
    return canonical or None


def normalize_vat_id_field(data):
    """pre_load helper: canonicalize data["vat_id"] when present."""
    if isinstance(data, dict) and "vat_id" in data:
        data = dict(data)
        data["vat_id"] = normalized_vat_id(data["vat_id"])
    return data
