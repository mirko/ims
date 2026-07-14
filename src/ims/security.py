from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pyramid.authentication import AuthTktCookieHelper
from pyramid.authorization import ACLHelper, Allow, Authenticated, Deny, Everyone

from .models import User

# Argon2id. memory_cost defaults to 32 MiB rather than the 64 MiB library
# default, so hashing/verification fits on small-RAM embedded targets (e.g.
# OpenWrt routers) without risking OOM; still well above the OWASP Argon2id
# minimum. Tunable per deployment via `ims.argon2_memory_cost` (KiB) - see
# configure_hasher(), called from the app factory and ims-initialize-db.
_DEFAULT_ARGON2_MEMORY_COST = 32 * 1024  # KiB (= 32 MiB)

_hasher = PasswordHasher(memory_cost=_DEFAULT_ARGON2_MEMORY_COST)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def configure_hasher(settings) -> None:
    """(Re)build the module password hasher from app settings. Honours
    `ims.argon2_memory_cost` (KiB), falling back to the 32 MiB default.
    Call once at startup, before any hashing or verification, so new hashes
    and login verifications use the configured cost. Existing stored hashes
    keep the cost recorded in them regardless."""
    global _hasher, _DUMMY_HASH
    memory_cost = int(
        settings.get("ims.argon2_memory_cost", _DEFAULT_ARGON2_MEMORY_COST)
    )
    _hasher = PasswordHasher(memory_cost=memory_cost)
    _DUMMY_HASH = None  # recompute lazily against the reconfigured hasher


# verified against on login attempts for UNKNOWN usernames, so the
# response time does not reveal whether an account exists
_DUMMY_HASH = None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:  # lazy: hashing is expensive at import time
        _DUMMY_HASH = hash_password("dummy-timing-equalizer")
    check_password(_DUMMY_HASH, password)


def check_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


class Root:
    """Single ACL for the whole app (matches gen1 semantics)."""

    __acl__ = [
        (Allow, Everyone, "public"),
        (Allow, Authenticated, "view"),
        (Allow, Authenticated, "edit"),
        (Allow, "role:admin", "admin"),
        (Deny, Everyone, "admin"),
    ]

    def __init__(self, request):
        pass


class SecurityPolicy:
    """Pyramid 2.x security policy: auth_tkt cookie carries the user id,
    identity is the User ORM object of the current request's session."""

    def __init__(self, secret: str, secure: bool = False):
        # sliding expiry: a captured ticket dies after 24h of inactivity
        # instead of living until the secret rotates
        self.helper = AuthTktCookieHelper(
            secret, hashalg="sha512", http_only=True, secure=secure,
            timeout=86400, reissue_time=3600,
        )
        self.acl = ACLHelper()

    def identity(self, request) -> User | None:
        # cache per request; called several times per request otherwise
        cached = getattr(request, "_ims_identity", ())
        if cached != ():
            return cached
        identity = None
        ticket = self.helper.identify(request)
        if ticket is not None:
            try:
                userid = int(ticket["userid"])
            except (TypeError, ValueError):
                userid = None
            if userid is not None:
                identity = request.dbsession.get(User, userid)
        request._ims_identity = identity
        return identity

    def authenticated_userid(self, request):
        user = self.identity(request)
        return user.id if user else None

    def permits(self, request, context, permission):
        principals = [Everyone]
        user = self.identity(request)
        if user is not None:
            principals += [Authenticated, f"user:{user.id}"]
            if user.admin:
                principals.append("role:admin")
        return self.acl.permits(context, principals, permission)

    def remember(self, request, userid, **kw):
        return self.helper.remember(request, userid, **kw)

    def forget(self, request, **kw):
        return self.helper.forget(request, **kw)
