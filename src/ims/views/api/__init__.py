from datetime import datetime, timezone


def json_error(request, status: int, **body):
    """4xx JSON response. With `tm.commit_veto = default_commit_veto`
    configured, any 4xx/5xx status also aborts the transaction — no manual
    `request.tm.abort()` calls as in gen1."""
    request.response.status_int = status
    return body


def validation_error(request, err):
    return json_error(request, 422, errors=err.messages)


def naive_utc(dt: datetime | None) -> datetime | None:
    """Normalize possibly timezone-aware input to naive UTC (storage
    convention)."""
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)
