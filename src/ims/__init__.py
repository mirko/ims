import os

from pyramid.config import Configurator
from pyramid.session import SignedCookieSessionFactory
from pyramid.settings import asbool

from .plugins import load_builtin_plugins
from .security import Root, SecurityPolicy, configure_hasher


def _secret(settings, env_var: str, ini_key: str) -> str:
    value = os.environ.get(env_var) or settings.get(ini_key)
    if not value:
        raise RuntimeError(
            f"Missing secret: set {env_var} in the environment or "
            f"{ini_key} in the ini file"
        )
    return value


def main(global_config, **settings):
    """Pyramid WSGI application factory."""
    auth_secret = _secret(settings, "IMS_AUTH_SECRET", "auth.secret")
    session_secret = _secret(settings, "IMS_SESSION_SECRET", "session.secret")
    secure_cookies = asbool(settings.get("ims.secure_cookies", "false"))
    configure_hasher(settings)  # ims.argon2_memory_cost (KiB), default 32 MiB

    # 4xx/5xx responses abort the request transaction
    settings.setdefault("tm.commit_veto", "pyramid_tm.default_commit_veto")

    load_builtin_plugins()

    with Configurator(settings=settings) as config:
        config.include("pyramid_jinja2")
        config.add_jinja2_search_path("ims:templates")

        config.set_session_factory(
            SignedCookieSessionFactory(
                session_secret, secure=secure_cookies, httponly=True
            )
        )
        config.set_security_policy(SecurityPolicy(auth_secret, secure=secure_cookies))
        config.set_root_factory(Root)
        config.set_default_permission("view")
        config.set_default_csrf_options(require_csrf=True)

        config.include(".models")
        config.include(".routes")
        config.scan(".views")

    return config.make_wsgi_app()
