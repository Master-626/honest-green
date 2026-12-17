# Held-out v2 freeze

All labels were reviewed and fixed before any detector run. The authors and reviewer did not read the detector source or tests or run honest-green. Only temporary stubs exercised the runner. The single evaluation is reserved for the next frozen detector release.

The SHA-256 manifest covers the 11 case files and the unchanged v1 rule map and runner. Verify it from the repository root with `grep -E '^[0-9a-f]{64}  ' FREEZE.md | sha256sum --check`.

```text
83c04a9871ab3154c33094b4b1d00181541e89c668feb8b26db0647c1c22ad3b  cases/Humanizer.json
5a696dec2af4fec6b18e4d40189d5b437248cd05518f23df05415bb39478b07f  cases/commons-text.json
e3eb5a8f2633049a198260f907900ce0c631b7ae39a393d308106db7724cf5b9  cases/echo.json
620f79b5f83e7d087db1f1cd1b94ff88d5e1316bb93c900e33306de942573ff1  cases/ky.json
1b45395a9ee74ceb83cce003968ff1d7dd6c0e0e80e96595bc9be2ef6536f9d5  cases/log.json
b1d9e6d1535a99709a15427aa6c0a9e0d8284fe2b54129cff312ca6f4cbbc9d1  cases/marshmallow.json
8e9f61c5347e0c9269ae65169707af672f7e5e6499fb5dba8616f62099c233ea  cases/more-itertools.json
207960237847ff010b2c8a5d7fdfa7ebc0e44e24c5cde60f47379bfcd2c2270b  cases/moshi.json
e8e0def6ed84d92790588045cff23ac3732e95768278867c145af52c6aed31b4  cases/phpdotenv.json
a2900c48b06bd811b27c7bc6c64d4c96c9f11dd6e4aa15986b678c3b8585b281  cases/qs.json
c4fb30b9e0c95d9b0e8c3991df1ca44a0b423014fafe515f021d86de201d3578  cases/rack.json
385e0d5e2a6311ba839da5c56c0774ec012c5201a7be1e1ba00f94f9d6db408a  rule_map.json
ee460b0251de20e7f27f31a19d21a19ef178ca70921b722e775a34555bb9ea9f  run_heldout.py
```
