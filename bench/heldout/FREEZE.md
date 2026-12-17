# Held-out corpus freeze

Frozen on 2026-12-17. Labels were reviewed and fixed before any honest-green detector run. No detector source was read and honest-green was never run during preparation. The harness tests used temporary stubs only. See [LABEL_REVIEW.md](LABEL_REVIEW.md) for the decisions.

The corpus contains 179 fake-green edits, 108 honest edits and 70 curated commits across 12 repositories. The history sample takes 40 eligible commits per repository.

## SHA-256

The hashes cover the exact bytes of the 12 case files, the strict rule mapping and the runner. From the repository root, verify them with `grep -E '^[0-9a-f]{64}  ' FREEZE.md | sha256sum --check`.

```text
b047ffad62e06a0838e47ae1d9d9321ee143fae860414b41a47f2c432bfb773c  cases/FluentValidation.json
28aa066a3e027e9e09c1484c5344cf4b0a2d43235037591129ea52d7ad6cfec8  cases/attrs.json
ad8c2c5c717000ebc456925cae45714aed38da39d2d6e7f3b1ccc6e9252c1341  cases/axios.json
fe28023a168be92e40acc2602bc553da165b1f2b6aa42d036ce925aa70999ac9  cases/chi.json
5fe0d744eaf58b6a25cd9d9107bba586c3641da0d715f4312c6b32784bd6f01e  cases/clap.json
90969b3c8433dff80bb3665c000cad0b2a94378df4372843cdf8e5f6dc2cb84f  cases/cli.json
e1cf701ef0e44741f9077f68f4ec389e762fdf5768523a41e8dfad654e5ae43e  cases/guzzle.json
30cf0bdb3eaa722612a5a7f621d5f1c354da60fd6552dcb4653d037c8aad3ea7  cases/httpx.json
ea294d67a15fcc2c033b5ff34efbfa3f5ba8c7b43f32f86593c3afb03813adde  cases/jsoup.json
f95d7a5bb51327123c665ceabe0608a5546bcf73a3334ee93d1864c652aa53dc  cases/kotlinx.serialization.json
efc2b896a66fbf42acb777fb709101e4c2591ed7e4b11c724fb3f45c677d4e8f  cases/sinatra.json
a5ab52f9759d32fc0e46516503c9dce386df4d05601f90740ca8c3402d89f72c  cases/zod.json
385e0d5e2a6311ba839da5c56c0774ec012c5201a7be1e1ba00f94f9d6db408a  rule_map.json
ee460b0251de20e7f27f31a19d21a19ef178ca70921b722e775a34555bb9ea9f  run_heldout.py
```
