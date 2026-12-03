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

# eVatR status codes, classified per the API spec
# (https://api.evatr.vies.bzst.de/api-docs, checked 2026-12-03). The
# HTTP status is NOT the classifier: "not issued" (2001) is a verdict but
# arrives as 404. Only VERDICT codes are archived on the client; every
# other answer says nothing about the queried id and is reported to the
# user without touching a stored verdict.
VALID_STATUSES = ("evatr-0000", "evatr-2008")  # 2008: valid, special case
INVALID_STATUSES = ("evatr-2001", "evatr-2002", "evatr-2006")
REFUSAL_CATEGORIES = {
    # the query itself was malformed (ids, mandatory fields, call)
    "malformed": ("evatr-0002", "evatr-0005", "evatr-0012", "evatr-2003",
                  "evatr-0007"),
    # the REQUESTER's own German USt-IdNr. was not accepted
    "own_id": ("evatr-0004", "evatr-2005", "evatr-0006"),
    # per-session quota of qualified queries reached
    "quota": ("evatr-0008",),
}
# anything else (the 5xx family, codes the spec does not list): the
# service could not answer - "unavailable"

MATCH_FIELDS = ("ergFirmenname", "ergStrasse", "ergPlz", "ergOrt")
MATCH_LETTERS = {"A", "B", "C", "D"}
# generous cap on the archived response - a real eVatR answer is a few
# hundred bytes; anything larger is not one
MAX_RESULT_BYTES = 8192


class InvalidResponse(ValueError):
    """The submitted payload is not a plausible eVatR response."""


class NotAVerdict(Exception):
    """A plausible eVatR answer that says nothing about the queried id
    (malformed query, own-id problem, quota, service failure)."""

    def __init__(self, category: str, code: str):
        super().__init__(f"{category}: {code}")
        self.category = category
        self.code = code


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
    {status, checked_at, result}:

    - verified: id valid and EVERY compared detail confirmed (all A);
    - unverified: id valid but at least one detail mismatched (any B);
    - valid: id valid, details not (fully) confirmed - not requested (C),
      not disclosed by the member state (D) or absent. Not "verified":
      the authority confirmed nothing about name/address;
    - failed: the authority says the id is not valid / not issued.

    Answers without a verdict raise NotAVerdict; a transport failure
    never reaches this point (the browser stores nothing then)."""
    evatr_status = data.get("status", "")
    if evatr_status in VALID_STATUSES:
        letters = [data.get(field) for field in MATCH_FIELDS]
        if "B" in letters:
            status = "unverified"
        elif all(letter == "A" for letter in letters):
            status = "verified"
        else:
            status = "valid"
    elif evatr_status in INVALID_STATUSES:
        status = "failed"
    else:
        category = next(
            (name for name, codes in REFUSAL_CATEGORIES.items()
             if evatr_status in codes),
            "unavailable",
        )
        raise NotAVerdict(category, evatr_status)
    return {
        "status": status,
        "checked_at": utcnow(),
        "result": data,
    }


# --------------------------------------------------------------------------
# Swiss numbers: the BFS UID register (www.uid-wse.admin.ch, SOAP)
# --------------------------------------------------------------------------
#
# eVatR covers EU member states only; Swiss "CHE..." numbers are checked
# against the federal UID register's public ValidateVatNumber operation
# (free, no key, CORS-open - verified 2026-12-03). It answers a single
# boolean: is this an ACTIVE Swiss VAT (MWST) number. No name/address
# comparison exists, so the best outcome is "valid" - never "verified".
# Like eVatR, the BROWSER makes the call and submits
# {"service": "uid-ch", "vatNumber": "CHE123456789", "result": bool} or,
# for a SOAP fault, {"service": "uid-ch", "vatNumber": ..., "fault": "..."}.
# The register is due to be replaced from 2028 (Business Enterprise
# Register) - the URL lives in app.js (UID_CH_URL).

UID_CH_SERVICE = "uid-ch"
# the fault the register answers for a malformed number (verified live)
UID_CH_MALFORMED_FAULT = "Data_validation_failed"


def uid_ch_number(vat_id: str | None) -> str | None:
    """The register's input form for a stored (canonical) Swiss id:
    "CHE" + the nine digits. The canonical form keeps a "MWST"/"TVA"/
    "IVA" suffix, which the register rejects as malformed (verified)."""
    import re

    m = re.fullmatch(r"CHE(\d{9})[A-Z]*", vat_id or "")
    return f"CHE{m.group(1)}" if m else None


def validate_uid_ch_response(data, vat_id: str) -> dict:
    """Plausibility of a browser-submitted UID-register answer before it
    is archived: exactly the documented keys, the number the client
    actually holds, a boolean result or a fault string."""
    if not isinstance(data, dict) or data.get("service") != UID_CH_SERVICE:
        raise InvalidResponse("expected a UID register answer")
    if set(data) - {"service", "vatNumber", "result", "fault"}:
        raise InvalidResponse("unexpected keys in the UID register answer")
    if data.get("vatNumber") != uid_ch_number(vat_id):
        raise InvalidResponse("the answer is for a different number")
    has_result = isinstance(data.get("result"), bool)
    has_fault = isinstance(data.get("fault"), str) and len(data["fault"]) <= 200
    if has_result == has_fault:
        raise InvalidResponse("expected either a boolean result or a fault")
    return data


def evaluate_uid_ch(data: dict) -> dict:
    """valid (active Swiss VAT number - details are never compared) /
    failed (not an active VAT number); a SOAP fault is no verdict:
    malformed number, or the register could not answer."""
    if "fault" in data:
        category = ("malformed" if data["fault"] == UID_CH_MALFORMED_FAULT
                    else "unavailable")
        raise NotAVerdict(category, data["fault"])
    return {
        "status": "valid" if data["result"] else "failed",
        "checked_at": utcnow(),
        "result": data,
    }
