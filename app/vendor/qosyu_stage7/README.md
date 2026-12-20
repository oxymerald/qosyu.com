# Vendored Stage 7 library (do not edit)

`stage7_lib.py` is the Stage 7 library of the research work (Прил. 7), copied byte for byte:

| | |
| --- | --- |
| Source | `07_stage7/stage7_lib.py`, archived in `QOSYU_Stage7_Evidence.zip` |
| Evidence archive SHA-256 | `07841bbaee5ddc8930fad1e415fad94f136fe5230c18ab8a9b74095a94089eea` |
| `stage7_lib.py` SHA-256 (line of the archive's `MANIFEST.sha256`) | `b6aabc0d8da7352f8410ca6a464b9a1519b06cabb6707045c749b438a6404cbc` |
| Tested with | NumPy 2.3.5, frozen `qosyu_research` (Stage 4 v1.1) |

What it contains:

- `construct_fast`: `P_constr_fast`, the exact O(1) + NumPy replica of the frozen construction of
  method P (588/588 Stage 4 instances: identical trace, routes and lengths);
- `RuinRecreate`: deterministic repair when the construction is stuck (C_ONLY-type dead end);
- `local_search_fast`: best-improvement relocate / swap / 2-opt with the frozen semantics.

It imports the frozen `qosyu_research` read-only and needs only NumPy (no OR-Tools). Every complete
plan goes through the frozen `Context.solution` (RouteEvaluator + DirectValidator).

## Rules

- Do not edit, reformat or lint `stage7_lib.py` (excluded in `pyproject.toml`).
- It is loaded only through `vendor.load_stage7()`, which refuses to import a file whose SHA-256
  differs from `STAGE7_LIB_SHA256`. Production glue lives in `app/services/routing_model.py`.
- Stage 7\* (autonomous `P_fast + R&R + 2-opt`) is outside the frozen methodology v1.1; the site
  labels it as such.
