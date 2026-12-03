"""USt-IdNr. verification via the BZSt eVatR REST API - evaluation side.

The qualified confirmation (qualifizierte Bestätigungsabfrage, § 18e
UStG): the AUTHORITY validates a foreign EU USt-IdNr. and compares the
submitted name/address against the member state's register, returning
per-field match letters (A match, B mismatch, C not requested, D not
disclosed). For a German business this - not a VIES lookup - is what
buys Vertrauensschutz (§ 6a Abs. 4 UStG); the full response is archived
on the client for documentation.

The HTTP call is made by the BROWSER, not by IMS (the API sends
`Access-Control-Allow-Origin: *`, verified 2026-07-13): the user
presses the button, app.js POSTs the query to the BZSt and hands the
raw response to `/api/clients/{id}/vat-check`, which validates its
shape here and derives the verdict. The IMS server itself therefore
never needs network access - only the user's browser does, and only
for this button. The trade-off is accepted (DECISIONS.md): the archive
records what the browser claims the BZSt answered; since the BZSt does
not sign its responses, a server-fetched archive would be equally
self-recorded.

API: https://api.evatr.vies.bzst.de/api-docs (REST since 2025-07-01,
replacing the XML-RPC interface retired 2025-11-30). eVatR answers
qualified queries for FOREIGN EU ids only; the requester authenticates
with their own German USt-IdNr.
"""

import json

from ..models.user import utcnow

EVATR_URL = "https://api.evatr.vies.bzst.de/app/v1/abfrage"

# the eVatR codes meaning "the queried USt-IdNr. is valid", per the API
# spec (https://api.evatr.vies.bzst.de/api-docs, checked 2026-12-03):
# 0000 plain valid; 2008 valid with a "Besonderheit" for the qualified
# part. (An earlier "evatr-0003" here does not exist in the spec, and
# 2008 was missing - a valid id answered with it was archived "failed".)
VALID_STATUSES = ("evatr-0000", "evatr-2008")

MATCH_FIELDS = ("ergFirmenname", "ergStrasse", "ergPlz", "ergOrt")
MATCH_LETTERS = {"A", "B", "C", "D"}
# generous cap on the archived response - a real eVatR answer is a few
# hundred bytes; anything larger is not one
MAX_RESULT_BYTES = 8192


class InvalidResponse(ValueError):
    """The submitted payload is not a plausible eVatR response."""


def validate_response(data) -> dict:
    """Check that browser-submitted `data` has the shape of an eVatR
    response before it is archived: a flat JSON object with scalar
    values, an `evatr-*` status, match letters from the A-D alphabet,
    and a bounded size. Returns the data; raises InvalidResponse."""
    if not isinstance(data, dict):
        raise InvalidResponse("expected the eVatR response object")
    if len(json.dumps(data)) > MAX_RESULT_BYTES:
        raise InvalidResponse("response too large to be an eVatR answer")
    for key, value in data.items():
        if not isinstance(key, str) or not isinstance(
            value, (str, int, float, bool, type(None))
        ):
            raise InvalidResponse("expected a flat object of scalar values")
    status = data.get("status")
    if not isinstance(status, str) or not status.startswith("evatr-"):
        raise InvalidResponse("missing evatr-* status")
    for field in MATCH_FIELDS:
        letter = data.get(field)
        if letter is not None and letter not in MATCH_LETTERS:
            raise InvalidResponse(f"{field} must be one of A/B/C/D")
    return data


def evaluate(data: dict) -> dict:
    """Derive the verdict from a validated eVatR response and return
    {status, checked_at, result} - status is verified/unverified/failed.
    verified: id valid and NO field answered "B" (mismatch);
    unverified: id valid but at least one mismatch;
    failed: id invalid (or the service refused the query).
    A transport failure never reaches this point: the browser stores
    nothing then - an unreachable service is not a verdict."""
    evatr_status = data.get("status", "")
    if evatr_status in VALID_STATUSES:
        letters = [data.get(field) for field in MATCH_FIELDS]
        status = "unverified" if "B" in letters else "verified"
    else:
        status = "failed"
    return {
        "status": status,
        "checked_at": utcnow(),
        "result": data,
    }
