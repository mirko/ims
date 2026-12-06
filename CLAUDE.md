# Working rules for this repository

- **VAT.md is the single point of truth for everything VAT-related**
  (treatments, identifiers, mandatory notices, enforcement, rendering
  contract). Read it before touching VAT behaviour; any change to VAT
  code, wording, model or UI must update VAT.md in the same commit. The
  cited statutes overrule VAT.md; VAT.md overrules the code.
- ARCHITECTURE.md is the current-state design reference (numbering
  integrity, business-year arithmetic, ownership, domain semantics);
  TEMPLATES.md owns the plugin/render contract. Keep the affected file
  current when those areas change.
- DECISIONS.md is the dated decision log: every design decision or
  reversal gets an entry in the same commit - it must survive even if
  the git history is squashed before release. Bug fixes are not
  decisions: what was broken and how it was fixed goes into the commit
  message, not into DECISIONS.md.
- Migration convention (since v0.1.0): installations exist and user
  data must survive. Every schema change ships its OWN Alembic revision
  with a data-preserving upgrade path, in the same commit. Revision
  1652e6cb0742 ("v0.1.0 initial schema") is the frozen baseline - never
  regenerate it. v0.1.0 is the first real release; 0.0.1a was internal
  only (never shipped; all installs were dev and are wiped) and its
  dev-era migrations were collapsed into this baseline - there is NO
  upgrade path from before v0.1.0.
- Development history stays in git as meaningful commits during
  development; the history MAY be squashed (partially or fully) before
  release - which is why decisions must live in DECISIONS.md, not only
  in commit messages. "Greenfield" refers to runtime installations only.
- README.md is the shop window: its Features and Limitations sections
  must stay current - update them in the same commit whenever a feature
  lands, a limitation appears, or one is lifted. Screenshots live in
  docs/screenshots/ (curated, refreshed when views change materially).
- Run the test suite (`.venv/bin/python -m pytest`) before committing;
  rendered-document assertions are part of the contract.
- Read DEVELOPMENT.md for process conventions, the pitfall catalog and
  the agreed open items/priorities before starting non-trivial work.
- Commit messages tell the story (what, why, and explicit "changed
  from gen1/earlier decision" notes). When a scripted doc edit fails to
  apply, never let the commit proceed without it - verify, then amend if
  it slipped.
