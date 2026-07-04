# Working rules for this repository

- **VAT.md is the single point of truth for everything VAT-related**
  (treatments, identifiers, mandatory notices, enforcement, rendering
  contract). Read it before touching VAT behaviour; any change to VAT
  code, wording, model or UI must update VAT.md in the same commit. The
  cited statutes overrule VAT.md; VAT.md overrules the code.
- ARCHITECTURE.md records the gen1->gen2 review and cross-cutting design
  decisions (numbering integrity, business-year arithmetic, ownership,
  plugin scoping). Keep it current when those areas change.
- Pre-release migration convention: no installations exist in the field,
  so schema changes are folded into the single initial Alembic revision
  (regenerate via `alembic revision --autogenerate` against an empty
  database). From the first release on, every change gets its own
  revision.
- Development history stays in git as meaningful commits - never squash
  it away; "greenfield" refers to runtime installations only.
- Run the test suite (`.venv/bin/python -m pytest`) before committing;
  rendered-document assertions are part of the contract.
- Read DEVELOPMENT.md for process conventions, the pitfall catalog and
  the agreed open items/priorities before starting non-trivial work.
- Commit messages tell the story (what, why, and explicit "changed
  from gen1/earlier decision" notes). When a scripted doc edit fails to
  apply, never let the commit proceed without it - verify, then amend if
  it slipped.
