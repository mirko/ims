from pyramid.httpexceptions import HTTPFound
from pyramid.renderers import render_to_response
from pyramid.response import Response
from pyramid.security import NO_PERMISSION_REQUIRED, forget, remember
from pyramid.view import forbidden_view_config, notfound_view_config, view_config
from time import monotonic

from sqlalchemy import select

from ..models import User
from ..schemas import UserSchema
from ..security import check_password, dummy_verify


def _page_context(request) -> dict:
    """Data embedded into every page (window.IMS) so the frontend does not
    have to fetch the current user before it can render anything."""
    user = request.identity
    return {
        "bootstrap": {
            "user": UserSchema().dump(user) if user else None,
        }
    }


@view_config(route_name="home", permission=NO_PERMISSION_REQUIRED)
def home(request):
    return HTTPFound(request.route_url("dashboard"))


@view_config(
    route_name="login",
    renderer="login.jinja2",
    request_method="GET",
    permission=NO_PERMISSION_REQUIRED,
)
def login_form(request):
    if request.identity is not None:
        return HTTPFound(request.route_url("dashboard"))
    return {"failed": False, "bootstrap": {"user": None}}


LOGIN_MAX_FAILURES = 5
LOGIN_LOCKOUT_SECONDS = 300


def _login_throttle(request) -> dict:
    # per-process state on the app registry (fresh per test app; a
    # multi-process deployment throttles per worker - good enough for a
    # single-tenant tool)
    return request.registry.setdefault("ims.login_failures", {})


@view_config(
    route_name="login",
    renderer="login.jinja2",
    request_method="POST",
    permission=NO_PERMISSION_REQUIRED,
)
def login(request):
    username = request.POST.get("username", "")
    password = request.POST.get("password", "")
    throttle = _login_throttle(request)
    fails, until = throttle.get(username, (0, 0.0))
    now = monotonic()
    if fails >= LOGIN_MAX_FAILURES and now < until:
        request.response.status = 429
        return {"failed": True, "locked": True, "bootstrap": {"user": None}}
    user = request.dbsession.execute(
        select(User).where(User.username == username)
    ).scalar_one_or_none()
    if user is not None and check_password(user.password_hash, password):
        throttle.pop(username, None)
        request.session.new_csrf_token()  # fresh token for the new identity
        headers = remember(request, user.id)
        target = "dashboard" if user.set_up else "settings"
        return HTTPFound(request.route_url(target), headers=headers)
    if user is None:
        # burn the same argon2 time a real verification would, so the
        # response time does not disclose whether the account exists
        dummy_verify(password)
    throttle[username] = (fails + 1, now + LOGIN_LOCKOUT_SECONDS)
    request.response.status = 403
    return {"failed": True, "bootstrap": {"user": None}}


@view_config(route_name="logout", request_method="POST", permission="view")
def logout(request):
    headers = forget(request)
    request.session.invalidate()
    return HTTPFound(request.route_url("login"), headers=headers)


@view_config(route_name="dashboard", renderer="dashboard.jinja2", permission="view")
def dashboard(request):
    if not request.identity.set_up:
        return HTTPFound(request.route_url("settings"))
    return _page_context(request)


@view_config(route_name="invoices", renderer="invoices.jinja2", permission="view")
def invoices(request):
    return _page_context(request)


@view_config(route_name="invoice_new", renderer="invoice_form.jinja2", permission="view")
def invoice_new(request):
    # issuing requires a completed profile (the pipeline enforces it with
    # 412 anyway); don't let the user fill a whole form first
    if not request.identity.set_up:
        return HTTPFound(request.route_url("settings"))
    ctx = _page_context(request)
    ctx["from_invoice_id"] = request.params.get("from")
    ctx["draft_id"] = request.params.get("draft")
    ctx["cancels_id"] = request.params.get("cancels")
    return ctx


@view_config(route_name="invoice_detail", renderer="invoice_detail.jinja2", permission="view")
def invoice_detail(request):
    ctx = _page_context(request)
    ctx["invoice_id"] = int(request.matchdict["id"])
    return ctx


@view_config(route_name="periodics", renderer="periodics.jinja2", permission="view")
def periodics(request):
    return _page_context(request)


@view_config(route_name="item_presets", renderer="item_presets.jinja2", permission="view")
def item_presets(request):
    return _page_context(request)


@view_config(route_name="text_presets", renderer="text_presets.jinja2", permission="view")
def text_presets(request):
    return _page_context(request)


@view_config(route_name="clients", renderer="clients.jinja2", permission="view")
def clients(request):
    return _page_context(request)


@view_config(route_name="client_new", renderer="client_form.jinja2", permission="view")
def client_new(request):
    ctx = _page_context(request)
    ctx["client_id"] = None
    return ctx


@view_config(route_name="client_detail", renderer="client_detail.jinja2", permission="view")
def client_detail(request):
    ctx = _page_context(request)
    ctx["client_id"] = int(request.matchdict["id"])
    return ctx


@view_config(route_name="client_edit", renderer="client_form.jinja2", permission="view")
def client_edit(request):
    ctx = _page_context(request)
    ctx["client_id"] = int(request.matchdict["id"])
    return ctx


@view_config(route_name="settings", renderer="settings.jinja2", permission="view")
def settings(request):
    return _page_context(request)


@forbidden_view_config()
def forbidden(request):
    if request.path.startswith("/api/"):
        response = render_to_response("json", {"error": "forbidden"}, request=request)
        response.status_int = 403
        return response
    return HTTPFound(request.route_url("login"))


@notfound_view_config()
def notfound(request):
    if request.path.startswith("/api/"):
        response = render_to_response("json", {"error": "not found"}, request=request)
        response.status_int = 404
        return response
    return Response("404 - not found", status=404, content_type="text/plain")
