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
