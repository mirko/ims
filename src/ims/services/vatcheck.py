"""USt-IdNr. verification via the BZSt eVatR REST API.

The qualified confirmation (qualifizierte Bestätigungsabfrage, § 18e
UStG): the AUTHORITY validates a foreign EU USt-IdNr. and compares the
submitted name/address against the member state's register, returning
per-field match letters (A match, B mismatch, C not requested, D not
disclosed). For a German business this - not a VIES lookup - is what
buys Vertrauensschutz (§ 6a Abs. 4 UStG); the full response is archived
on the client for documentation.

This is deliberately the ONE outbound network call IMS can make, and it
only ever runs when the user presses the verify button - never
implicitly (offline-first rule; README states the exception).

API: https://api.evatr.vies.bzst.de/api-docs (REST since 2025-07-01,
replacing the XML-RPC interface retired 2025-11-30). eVatR answers
qualified queries for FOREIGN EU ids only; the requester authenticates
with their own German USt-IdNr.
"""

import json
import urllib.error
import urllib.request

from ..models.user import utcnow

EVATR_URL = "https://api.evatr.vies.bzst.de/app/v1/abfrage"
TIMEOUT = 20

VALID_STATUS = "evatr-0000"
# valid, but the qualified part could not run (missing fields)
VALID_UNQUALIFIED_STATUS = "evatr-0003"


class VatCheckError(Exception):
    """The check could not be performed (transport/service failure) -
    distinct from a NEGATIVE result, which is a regular outcome."""


def evatr_request(payload: dict) -> tuple[int, dict]:
    """One POST to the BZSt. Module-level on purpose: tests monkeypatch
    this name so the suite stays strictly offline."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        EVATR_URL, data=body,
        headers={"Content-Type": "application/json", "User-Agent": "IMS"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # 400/403 carry a JSON body with the evatr-* status
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except Exception:
            raise VatCheckError(f"BZSt returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise VatCheckError(f"BZSt not reachable: {exc}") from exc


def check(user, client) -> dict:
    """Run the qualified confirmation for `client` and return
    {status, checked_at, result} - status is verified/unverified/failed.
    verified: id valid and NO field answered "B" (mismatch);
    unverified: id valid but at least one mismatch;
    failed: id invalid (or the service refused the query).
    Transport failures raise VatCheckError instead - an unreachable
    service is not a verdict about the id."""
    code, data = evatr_request({
        "anfragendeUstid": (user.vat_id or "").replace(" ", ""),
        "angefragteUstid": (client.vat_id or "").replace(" ", ""),
        "firmenname": client.name_full or "",
        "strasse": f"{client.street or ''} {client.house_nr or ''}".strip(),
        "plz": client.zip_code or "",
        "ort": client.city or "",
    })
    evatr_status = data.get("status", "")
    if evatr_status in (VALID_STATUS, VALID_UNQUALIFIED_STATUS):
        letters = [
            data.get(field)
            for field in ("ergFirmenname", "ergStrasse", "ergPlz", "ergOrt")
        ]
        status = "unverified" if "B" in letters else "verified"
    else:
        status = "failed"
    return {
        "status": status,
        "checked_at": utcnow(),
        "result": data,
    }
