# Working rules for this repository

- **VAT.md is the single point of truth for everything VAT-related**
  (treatments, identifiers, mandatory notices, enforcement, rendering
  contract). Read it before touching VAT behaviour; any change to VAT
  code, wording, model or UI must update VAT.md in the same commit. The
  cited statutes overrule VAT.md; VAT.md overrules the code.
- ARCHITECTURE.md is the current-state design reference (numbering
  integrity, business-year arithmetic, ownership, domain semantics);
  TEMPLATES.md owns the plugin/render contract; HISTORY.md archives the
  gen1 review. Keep the affected file current when those areas change.
- DECISIONS.md is the dated decision log: every design decision or
  reversal gets an entry in the same commit - it must survive even if
  the git history is squashed before release.
- Pre-release migration convention: no installations exist in the field,
  so schema changes are folded into the single initial Alembic revision
  (regenerate via `alembic revision --autogenerate` against an empty
  database). From the first release on, every change gets its own
  revision.
- Development history stays in git as meaningful commits during
  development; the history MAY be squashed (partially or fully) before
  release - which is why decisions must live in DECISIONS.md, not only
  in commit messages. "Greenfield" refers to runtime installations only.
- Run the test suite (`.venv/bin/python -m pytest`) before committing;
  rendered-document assertions are part of the contract.
- Read DEVELOPMENT.md for process conventions, the pitfall catalog and
  the agreed open items/priorities before starting non-trivial work.
- Commit messages tell the story (what, why, and explicit "changed
  from gen1/earlier decision" notes). When a scripted doc edit fails to
  apply, never let the commit proceed without it - verify, then amend if
  it slipped.
