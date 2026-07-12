# IMS

A small self-hosted invoice management system: clients, invoices (with
items, multiple VAT rates, cancellations, recurring invoices), PDF
generation via LaTeX, per-business-year invoice numbering.

Second generation: Pyramid 2 / SQLAlchemy 2 / marshmallow 4 backend,
server-rendered pages with Alpine.js and Bootstrap 5 (all assets vendored,
no build step). The original code base is preserved on the `master` branch;
see [ARCHITECTURE.md](ARCHITECTURE.md) for the review and the reasoning
behind the rewrite.

## Getting started

    python3 -m venv .venv
    .venv/bin/pip install -e ".[dev]"

    # create the schema (Alembic) and the first user; the user starts
    # with example text/item presets (skip with --no-examples)
    .venv/bin/ims-initialize-db development.ini --username admin

    .venv/bin/pserve development.ini
    # -> http://127.0.0.1:6543

For PDF invoices a LaTeX toolchain is required at runtime: `latexmk` or
`pdflatex` and the `eso-pic` package (the customized `g-brief2` class ships vendored)
(Debian: `texlive-latex-extra`). The plain-text invoice template works
without it.

## Tests

    .venv/bin/python -m pytest

## Production

- Provide secrets via the environment; the app refuses to start without them:

      export IMS_AUTH_SECRET="$(openssl rand -hex 32)"
      export IMS_SESSION_SECRET="$(openssl rand -hex 32)"

- `production.ini` sets `ims.secure_cookies = true`; serve via HTTPS behind
  a reverse proxy and keep the `trusted_proxy` settings in sync.
- Schema upgrades: `alembic -c production.ini upgrade head`.

## Layout

    src/ims/
      models/       SQLAlchemy 2 models (request-scoped sessions)
      schemas/      marshmallow schemas (validation/serialisation)
      services/     invoice issuing pipeline
      plugins/      number generators, invoice templates, renderers
      views/        pages (Jinja2) and JSON API under /api/
      templates/    page templates
      static/       app.js/app.css + vendored, version-pinned libraries
      migrations/   Alembic environment and revisions
    tests/          pytest + WebTest suite
