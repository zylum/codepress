# Skill: Verify

Run verification gates before a Galley status transition.

The trust boundary is the compiler, not the model.

---

## The verifier principle

**The verifier must not be the builder.**

An agent that built the code has motivated reasoning — it will interpret ambiguous tests charitably and find workarounds that "technically pass." Verification is only trustworthy when run in a fresh context that has not seen the build process.

If you are the agent that built this Galley: run `codepress verify <galley>`. It reads `engines.verifier`, issues a verification ticket, and prints (or with `--run`, dispatches) a fresh verifier session given the spec and artefacts only. Do not self-verify.

If you are the verifier: read only the Galley spec, acceptance criteria, and the artefacts. Do not read build history, builder commentary, or slug files. Evaluate against what was promised, not what was attempted.

---

## When to use

Before advancing `building → verifying` or `verifying → done`.
Also run when any Slug completes to catch regressions early.

---

## Steps

1. **Run the mechanical check first:**
   ```
   codepress check <galley>
   ```
   This runs the galley's `verify:` gates fresh (from `codepress.md`) and
   evaluates every bound acceptance criterion — `test:` refs via the
   `test-runner:` template, `check:` commands, ticked `manual:` rejection.
   Do not proceed to judgment without its per-AC output in hand.
2. Check `holdout: true` in the Galley frontmatter — if set, ask the reviewer for
   additional criteria before starting.
3. **Judgment checklist** — per slug, what the machine cannot see (derived from
   the operating rules):
   - **Mock audit:** does any test named in an AC mock the very unit it claims to
     verify? (dod.md test-quality rule — mock-theatre goes green while broken)
   - **Wiring grep:** does every new function, tool, or route have a real caller?
     Grep and confirm — dead code presented as done is a fail.
   - **Convention check:** were conventions and config edited at the source
     (templates, codepress.md), not shadow-copied or bypassed?
   - **Manual steps:** is any `manual:` AC ticked? It must be unticked — a human
     attests it here, in the Verdict.
4. **Write the `## Verdict` block** in the galley's `review.md`:
   ```
   AC1: pass-test — <what ran, and its result>
   AC2: pass-human — <who saw what>
   AC3: fail — <what broke>
   s1-export/AC4: pass-agent — <a slug's manual step you carried out>
   verified-by: <your engine name>
   verified-on: <YYYY-MM-DD>
   verified-agent: <your agent role, e.g. test-engineer>
   verified-model: <your model>
   verified-session: <the ticket printed by `codepress verify`>
   verification-approved-by: <human — required at critical risk>
   builders-attested-by: <human — high/critical only, where no telemetry records who built the galley>
   ```
   One line per acceptance criterion, saying **how** it was verified. Evidence is
   what you observed, not what the builder reported.

   | Outcome | Means | Allowed on |
   |---|---|---|
   | `pass-test` | a test or check ran and passed | `test:` and `check:` criteria |
   | `pass-agent` | you judged it, by inspection or by doing the step | any; not a manual step on high or critical work |
   | `pass-human` | a person did it or saw it | any |
   | `exception` | accepted unmet: give the reason and `approved-by: <human>` | any; never approve it yourself |
   | `not-verified` | nobody checked it | blocks done |
   | `fail` | it does not hold | blocks done |

   A bare `pass` is refused: it hides how, and whether, the criterion was checked. A galley-level
   pass cannot cover a slug: give every `manual:` or unticked slug criterion its own line,
   `<slug-id>/ACn: <outcome> — <evidence>`. Write `not-verified` rather than guess. The `done` gate refuses an incomplete verdict, any
   `fail`, or a verdict whose independence is below what the galley's risk
   requires (the highest slug risk; `security_sensitive` counts as critical):

   | Risk | Required | Satisfied by |
   |---|---|---|
   | low | agent-session | a different agent in a fresh verify-mode session (same engine is fine) |
   | medium | context-session | a session started by `codepress verify` (the ticket) |
   | high | engine (floor) | an engine that built no slug of the galley |
   | critical | engine+human (floor) | that, plus `verification-approved-by:` |

   At high and critical, "a different engine" needs a record of who built the galley. On a clone without its
   telemetry the gate refuses unless a human adds `builders-attested-by:`. Never write that line yourself.
   A different agent alone never counts. A bare `verified-by:` (older verdicts) is
   judged by the engine rule. Config may raise these levels, never lower the floors.

**All pass:** proceed with the status transition (`codepress galley move <galley> done`).

**Any fail:**
- Stop the transition immediately
- Record the fail line(s) in the Verdict block
- Add a failure Signal to `review.md` using the structured format:
  ```yaml
  type: failure
  what-failed: "<gate or criterion>"
  why: "<root cause>"
  rule-changed: "<generalizable lesson>"
  ```
- Report to human. Do not proceed until resolved or explicitly waived
  (`--force` records a waiver line in review.md).

**Waiving a gate** — add to Galley frontmatter:
```yaml
verify-waived: [lint]
```
Waived gates are still run; failure is recorded but does not block.

---

## The rule

> Do not ship code that has not been verified.
> "I think it works" is not the same as "It passes `pytest`."
