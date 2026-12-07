# Benchmarks (CP09)

Small, fixed galley specs, one per kind of change: simple feature, multi-file feature, architecture, API,
security-sensitive change, bug fix, documentation, refactor. They are fixtures, not a new entity.

To compare configurations:

1. Build the same benchmark as a galley in a scratch project under each configuration (engine, agents,
   models).
2. Score each attempt with `codepress eval run --bench tests/fixtures/bench/<kind> --galley <attempt> --config <label>`.
3. Compare with `codepress eval compare --bench <kind> --config A --config B`.

A benchmark's identity is the sha256 of its spec. Editing a spec makes earlier records incomparable, and
`compare` refuses them.
