# Vendored reference data: provenance, licenses, refresh

Every file here is a VERBATIM copy of a public source (gen1 kept the
same convention in `ims/data/sources.txt`). No runtime network access:
refreshing means downloading the source again, replacing the file, and
DIFFING IT like a dependency bump before committing (supply-chain
rule). Parsers live in `src/ims/refdata.py`; column/format changes
upstream surface there and in the test suite.

| File | Contents | Source | License |
|---|---|---|---|
| `country-codes.csv` | ISO 3166 countries + ISO 4217 currencies | https://github.com/datasets/country-codes → `data/country-codes.csv` (master) | ODC-PDDL-1.0 (per `datapackage.yml`; the underlying ISO lists are facts - see the dataset's README note on ISO's position) |
| `vat-rates.json` | EU VAT rates with effective periods | https://github.com/ibericode/vat-rates → `vat-rates.json` (successor of gen1's `adamcooke/vat-rates` / jsonvat.com, same project lineage) | MIT |
| `unit-codes.json` | UN/ECE Recommendation N°20 units of measure (e-invoice BT-130) | KoSIT XRepository, https://www.xrepository.de/api/xrepository/urn:xoev-de:kosit:codeliste:rec20_3/download/UN_ECE_Recommendation_N_20_3.json - the exact list the XRechnung validator enforces | no explicit license; published by KoSIT (Koordinierungsstelle für IT-Standards) as public administrative data; the underlying UNECE recommendation is freely usable |
| `vendor/` (static) | Bootstrap, Alpine.js, Chart.js | npm registry tarballs, verified against `dist.integrity` | their respective licenses (MIT) |

History:

- gen1 fetched `country-codes.json` from `data.okfn.org` (documented in
  gen1's `sources.txt`); that host is gone and the dataset no longer
  ships JSON - since 2026-07 the CSV from the GitHub repository is the
  canonical distribution and is vendored as-is.
- `vat-rates.json` was refreshed 2026-07 from format v2 (adamcooke,
  last data ~2015) to ibericode's v4 (`items` keyed by country,
  newest-first effective periods) - EE/FI rate changes of 2024/25 came
  with it.
- `unit-codes.json` first vendored 2026-07 (rec20 version 3).
