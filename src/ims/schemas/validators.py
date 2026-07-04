from marshmallow import ValidationError


def member_of(container_getter, label: str):
    """Validator factory: value must be a key of the (lazily loaded)
    container. marshmallow 4 no longer supports validators that merely
    return False - they must raise."""

    def _validate(value):
        if value not in container_getter():
            raise ValidationError(f"Unknown {label}: {value!r}")

    return _validate
