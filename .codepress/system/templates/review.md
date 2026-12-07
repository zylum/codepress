# Review: {galley-name}

## Signals
<!-- Raw observations from delivery — one bullet per thing you noticed. No filtering. -->

## Surprises
<!-- What didn't match expectations — harder, easier, different than shaped. -->

## Findings
<!-- Optional. What reviewers (human, agent or test) found, as a ```yaml list — see
     system/schema/finding.schema.yaml. Each needs id, source, severity, category, description;
     add `class:` so recurrences across galleys can be counted. Leave rework_cost empty (never 0). -->

## Cost

<!-- `codepress costs <galley> --markdown` — token quota (input + output) and money (incl. cache) per basis -->

## Pattern candidates
<!-- Signals seen in 2+ galleys, or immediately generalizable. Agent drafts; human approves. -->

## Evidence
<!-- Proof the galley is done: commits, test runs, links. Required to reach `done`.
     Cite what you observed, not what you intended. -->

## Knowledge updates
<!-- What changed: concepts.md, glossary.md, current-state.md, decisions/. One line each. -->

## Entropy
<!-- Did we improve the system or just deliver a feature? -->
- Rule discovered:
- Plateau detected: yes / no
- What would make the next galley 20% cheaper:
- Holdout verdict:

## Verdict
<!-- Written by the VERIFIER only — never the builder. Start the session with
     `codepress verify <galley>`, which prints a ticket. `codepress galley move <galley> done`
     refuses an incomplete verdict, any `fail`, or one less independent than the galley's
     risk requires (its highest slug risk; security_sensitive counts as critical):
       low      agent-session    a different agent in a fresh verify-mode session
       medium   context-session  a session started by `codepress verify` (the ticket)
       high     engine           an engine that built no slug of this galley
       critical engine+human     that, plus verification-approved-by
     See skills/verify.md. One line per acceptance criterion saying HOW it passed, a line for
     every manual or unticked slug criterion (<slug-id>/ACn), then attribution.
     Outcomes: pass-test (a test or check ran), pass-agent (an agent judged it), pass-human
     (a person did or saw it), exception (reason + approved-by), not-verified, fail.
     A bare `pass` is refused.

AC1: pass-test — <what ran, and its result>
AC2: pass-human — <who saw what>
AC3: exception — <why it is accepted unmet> — approved-by: <human>
<slug-id>/AC2: pass-human — <a manual step in a slug>
verified-by: <verifier engine>
verified-on: <YYYY-MM-DD>
verified-agent: <agent role, e.g. test-engineer>
verified-model: <model>
verified-session: <the ticket printed by `codepress verify`>
verification-approved-by: <human — required at critical risk>
builders-attested-by: <human — high/critical, only where no telemetry records the builders>
-->
