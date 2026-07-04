from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pyramid.authentication import AuthTktCookieHelper
from pyramid.authorization import ACLHelper, Allow, Authenticated, Deny, Everyone

from .models import User

_hasher = PasswordHasher()  # Argon2id with library defaults


def hash_password(password: str) -> str:
    return _hasher.hash(password)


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
        self.helper = AuthTktCookieHelper(
            secret, hashalg="sha512", http_only=True, secure=secure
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
