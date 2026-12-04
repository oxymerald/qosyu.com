# Vendored research model (do not edit)

`qosyu_research/` is the QOSYU routing model from the research work
«Разработка интеллектуальной платформы QOSYU … и исследование алгоритмов
оптимизации логистических маршрутов» (A. Akhmetzhanov, 2026): method **P**
(mass- and time-aware insertion with ε-threshold, relocate/swap local search)
and its control and baselines (C, B0–B3, EXACT).

## Provenance

| | |
| --- | --- |
| Source archive | `QOSYU_Research_Stage4_v1_1.zip` (Прил. 2 of the research work) |
| Archive SHA-256 | `6b56b754ad0ef35b9064fe2ffdc1bad629303f9a726fa298f26de5dcf7d1c8bd` |
| Archive `MANIFEST.sha256` SHA-256 | `f34d8d3e7b8704d9d7b0108d48cf4db4f50423dea2069285b5cdddb3227c7421` (24 613 entries) |
| Methodology | Freeze v1.0 + v1.1 PATCH, locked ε* = 1/10 (`configs/parameter_lock.json`) |

Files were extracted from the archive, not from a working copy. `MANIFEST.sha256`
here contains the archive's own manifest lines for exactly the files that were
copied (paths are archive-relative):

| Archive path | Location in this repository |
| --- | --- |
| `src/qosyu_research/**` (all 37 files) | `app/vendor/qosyu_research/` |
| `configs/parameter_lock.json`, `.sha256` | `app/vendor/configs/` |
| one `datasets/exact-small/…` instance and its archived `runs/…/P` result | `tests/fixtures/qosyu_research/` |

## Rules

- Do not edit, reformat or lint anything in `qosyu_research/` or `configs/`.
  `tests/test_vendor_qosyu_research.py` fails on any byte change or extra file.
  `.gitattributes` disables line-ending conversion for these paths, and ruff
  excludes them.
- Production glue (input mapping, road-approximate matrices, fallbacks) lives
  outside this directory.
- Import with `vendor.enable_qosyu_research()`, then `import qosyu_research`.
- The golden test reruns P on the exact-small example from § 2.5 of the work
  and requires the archived routes and schedules (24 607 m, two routes) exactly.

## Dependencies and runtime

Methods P, C, B0, B1, B2 and the validators use only the Python standard
library. `numpy` is needed only by `generator/` and `analysis/`, OR-Tools only by
B3 (`ortools_adapter.py`, imported lazily); neither is imported by production
code, and no dependency was added. The archive declares Python ≥ 3.12; all
files compile and the golden test passes on the production Python 3.11.
