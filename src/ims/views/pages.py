from importlib.metadata import version

from pyramid.httpexceptions import HTTPFound
from pyramid.renderers import render_to_response
from pyramid.response import Response
from pyramid.security import NO_PERMISSION_REQUIRED, forget, remember
from pyramid.view import forbidden_view_config, notfound_view_config, view_config
from time import monotonic

from sqlalchemy import select

from .. import l10n
from ..buildinfo import revision
from ..models import User
from ..schemas import UserSchema
from ..security import check_password, dummy_verify


def _ui_lang(request) -> str:
    """Interface language: the user's locale_interface, else the
    browser's Accept-Language, else English. Only the LANGUAGE part
    selects the catalog; the full locale still drives number/date
    formatting in the frontend."""
    user = request.identity
    if user is not None and user.locale_interface:
        return user.locale_interface
    offers = l10n.ui_languages()
    try:
        matches = request.accept_language.acceptable_offers(offers)
        return matches[0][0] if matches else l10n.DEFAULT_LANGUAGE
    except Exception:
        return l10n.DEFAULT_LANGUAGE


def _page_context(request) -> dict:
    """Data embedded into every page (window.IMS) so the frontend does not
    have to fetch the current user before it can render anything. The UI
    string catalog rides along: `ui` for Jinja, bootstrap.i18n for JS."""
    user = request.identity
    lang = _ui_lang(request)
    catalog = l10n.ui_catalog(lang)
    return {
        "lang": lang,
        "ui": catalog,
        "bootstrap": {
            "user": UserSchema().dump(user) if user else None,
            "i18n": catalog,
        },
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
    lang = _ui_lang(request)
    return {"failed": False, "lang": lang, "ui": l10n.ui_catalog(lang),
            "bootstrap": {"user": None, "i18n": l10n.ui_catalog(lang)}}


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
        lang = _ui_lang(request)
        return {"failed": True, "locked": True, "lang": lang,
                "ui": l10n.ui_catalog(lang),
                "bootstrap": {"user": None, "i18n": l10n.ui_catalog(lang)}}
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
    lang = _ui_lang(request)
    return {"failed": True, "lang": lang, "ui": l10n.ui_catalog(lang),
            "bootstrap": {"user": None, "i18n": l10n.ui_catalog(lang)}}


@view_config(route_name="logout", request_method="POST", permission="view")
def logout(request):
    headers = forget(request)
    request.session.invalidate()
    return HTTPFound(request.route_url("login"), headers=headers)


@view_config(route_name="dashboard", renderer="dashboard.jinja2", permission="view")
def dashboard(request):
    if not request.identity.set_up:
        return HTTPFound(request.route_url("settings"))
    return _page_context(request) | {
        "app_version": version("ims"),
        "app_revision": revision(),
    }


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
    # edit-last: re-issue an already issued invoice under its number
    ctx["edit_id"] = request.params.get("edit")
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
