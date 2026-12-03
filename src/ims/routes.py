from importlib.metadata import version

from pyramid.security import NO_PERMISSION_REQUIRED
from pyramid.static import QueryStringConstantCacheBuster

from .buildinfo import revision


def includeme(config):
    config.add_static_view(
        "static", "ims:static", cache_max_age=86400, permission=NO_PERMISSION_REQUIRED
    )
    # bust browser caches on every DEPLOY, not only on version bumps: the
    # token is version + build revision (the one baked into the wheel, see
    # buildinfo). Keyed on the version alone, deploys without a bump mixed
    # fresh templates with day-old cached app.js until a hard reload. No
    # revision known (tarball without IMS_SOURCE_REVISION): version only.
    rev = revision()
    token = f"{version('ims')}-{rev}" if rev else version("ims")
    config.add_cache_buster("ims:static", QueryStringConstantCacheBuster(token))

    # pages
    config.add_route("home", "/")
    config.add_route("login", "/login")
    config.add_route("logout", "/logout")
    config.add_route("dashboard", "/dashboard")
    config.add_route("invoices", "/invoices")
    config.add_route("invoice_new", "/invoices/new")
    config.add_route("invoice_detail", r"/invoices/{id:\d+}")
    config.add_route("text_presets", "/text-presets")
    config.add_route("item_presets", "/item-presets")
    config.add_route("periodics", "/periodics")
    config.add_route("clients", "/clients")
    config.add_route("client_new", "/clients/new")
    config.add_route("client_edit", r"/clients/{id:\d+}/edit")
    config.add_route("settings", "/settings")

    # JSON API
    config.add_route("api.user", "/api/user")
    config.add_route("api.user_smtp_test", "/api/user/smtp-test")
    config.add_route("api.refdata", "/api/refdata")
    config.add_route("api.clients", "/api/clients")
    config.add_route("api.client", r"/api/clients/{id:\d+}")
    config.add_route("api.client_vat_check", r"/api/clients/{id:\d+}/vat-check")
    config.add_route("api.invoices", "/api/invoices")
    config.add_route("api.invoice_drafts", "/api/invoices/drafts")
    config.add_route("api.invoices_archive", "/api/invoices/archive")
    config.add_route("api.invoices_printout", "/api/invoices/printout")
    config.add_route("api.invoice_reminders_due", "/api/invoices/reminders-due")
    config.add_route("api.invoice_preview", "/api/invoices/preview")
    config.add_route("api.invoice", r"/api/invoices/{id:\d+}")
    config.add_route("api.invoice_einvoice", r"/api/invoices/{id:\d+}/einvoice")
    config.add_route("api.invoice_email", r"/api/invoices/{id:\d+}/email")
    config.add_route("api.invoice_issue", r"/api/invoices/{id:\d+}/issue")
    config.add_route("api.invoice_cancel", r"/api/invoices/{id:\d+}/cancel")
    config.add_route("api.invoice_notices", r"/api/invoices/{id:\d+}/notices")
    config.add_route("api.payment_notice", r"/api/payment-notices/{id:\d+}")
    config.add_route("api.item_presets", "/api/item-presets")
    config.add_route("api.item_preset", r"/api/item-presets/{id:\d+}")
    config.add_route("api.text_presets", "/api/text-presets")
    config.add_route("api.text_preset", r"/api/text-presets/{id:\d+}")
    config.add_route("api.periodics", "/api/periodics")
    config.add_route("api.periodic", r"/api/periodics/{id:\d+}")
    config.add_route("api.periodic_issue", r"/api/periodics/{id:\d+}/issue")
    config.add_route("api.stats_monthly", "/api/stats/monthly")
