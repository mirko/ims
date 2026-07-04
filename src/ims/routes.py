from pyramid.security import NO_PERMISSION_REQUIRED


def includeme(config):
    config.add_static_view(
        "static", "ims:static", cache_max_age=3600, permission=NO_PERMISSION_REQUIRED
    )

    # pages
    config.add_route("home", "/")
    config.add_route("login", "/login")
    config.add_route("logout", "/logout")
    config.add_route("dashboard", "/dashboard")
    config.add_route("invoices", "/invoices")
    config.add_route("invoice_new", "/invoices/new")
    config.add_route("invoice_detail", r"/invoices/{id:\d+}")
    config.add_route("clients", "/clients")
    config.add_route("client_new", "/clients/new")
    config.add_route("client_detail", r"/clients/{id:\d+}")
    config.add_route("client_edit", r"/clients/{id:\d+}/edit")
    config.add_route("settings", "/settings")

    # JSON API
    config.add_route("api.user", "/api/user")
    config.add_route("api.refdata", "/api/refdata")
    config.add_route("api.clients", "/api/clients")
    config.add_route("api.client", r"/api/clients/{id:\d+}")
    config.add_route("api.client_summary", r"/api/clients/{id:\d+}/summary")
    config.add_route("api.invoices", "/api/invoices")
    config.add_route("api.invoice_preview", "/api/invoices/preview")
    config.add_route("api.invoice", r"/api/invoices/{id:\d+}")
    config.add_route("api.invoice_cancel", r"/api/invoices/{id:\d+}/cancel")
    config.add_route("api.periodics", "/api/periodics")
    config.add_route("api.periodic_issue", r"/api/periodics/{id:\d+}/issue")
    config.add_route("api.stats_monthly", "/api/stats/monthly")
