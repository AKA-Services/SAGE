# Engineering method v1.0

Specification-Driven Development (SDD) and Test-Driven Development (TDD) are the default for substantive personal SAGE and SEEM engineering assignments. A task-level brief is usually sufficient. The frozen GPS/MOHID living specifications and their existing test and acceptance gates continue to govern that work.

## Before implementation

1. Record the task reference, responsible worker, exact base, expected outcome, boundaries, and stop point. Link the governing specification or issue. State any consequential uncertainty before work that depends on it.
2. Write observable acceptance criteria for changed behavior, relevant failure paths, and important invariants. Map each criterion to the verification command or artifact that can prove it. For a multi-step change, list the order of implementation and the relevant files or interfaces. Keep this in the existing task or handoff when that is enough.
3. Choose the smallest suitable verification layer. Use a unit, integration, acceptance, regression, or provider-contract test as appropriate. Use source, diff, schema, reproducibility, or dry-run checks for research, documentation, and configuration when behavior-oriented tests do not apply.

## Implement and verify

- Where TDD applies, run the new targeted test on the baseline before changing production behavior. Record the command, revision, exit status, and intended failure. A broken runner, missing dependency, or unrelated failing check is not evidence that the test caught the intended gap.
- Make the smallest scoped implementation and run the same test to passing. If refactoring is useful, preserve the observed behavior and rerun the targeted and relevant regression checks. Record the final exact commit and results, including failures, skips, and accepted limitations. Keep frozen expected outcomes intact unless the specification owner authorizes a separate change.
- Record evidence when each phase occurs. For work already completed, classify the history as recorded test-first, regression verified with test-first history unknown, or not applicable. Use authentic artifacts and logs. Keep the original commit history.

## Handoff and review

The handoff links the brief, plan, criterion-to-evidence mapping, code/test results and exit codes, final commit, CI, and unresolved gaps. The independent reviewer checks the final diff against the brief, verifies the cited behavior and failure modes, checks that tests were preserved, and records observed evidence separately from any unknown sequence. For meaningful changes, existing repository CI should exercise observable acceptance behaviors where practical. A green suite verifies outcomes at a commit. It cannot establish when a test was written.

Where available, a pinned session-evidence tool can help find a specification reference, recorded command order, a failing test result, and a later passing result. Treat those as observations from the supplied session. Closing the acceptance gate still requires SAGE or the designated reviewer to compare the specification, exact revision, test result and CI evidence. Partial sessions, missing output or ambiguous order leave methodology adherence unverified. Skills guide the workflow and confer no execution or merge rights.

## Source and applicability

- **SDD for substantive features.** GitHub Spec Kit's shorter path defines the specification, makes a plan, turns it into implementable tasks, implements, and checks convergence. Use those steps in the existing task brief and handoff. Select the fuller path's clarification, checklist, and cross-artifact analysis when the change warrants them. This process uses existing repository tools and does not require the Spec Kit CLI. [GitHub Spec Kit quickstart at a5f5367](https://github.com/github/spec-kit/blob/a5f53678faceb3264f7c5ebeb62ef6221eefb652/docs/quickstart.md#recommended-process)
- **TDD for changed behavior.** Use the failing-test, passing-test, and refactoring cycle described by Martin Fowler. For bounded bug fixes, PStack's pinned TDD skill specifies the closest executable regression, confirmation that it fails for the intended reason, a minimal correction, and rerunning the same check. When a focused test is impractical, document the closest useful verification and the unavailable test-first evidence. The pinned Superpowers skills inform the project-local planning adaptation and the recorded test steps. [Martin Fowler on TDD](https://martinfowler.com/bliki/TestDrivenDevelopment.html) · [PStack TDD at 9cff017](https://github.com/painhardcore/pstack/blob/9cff01709d27e76b9ca26cbd89ecc5e75d61cf98/skills/tdd/SKILL.md) · [Superpowers planning at 22f0b46](https://github.com/obra/superpowers/blob/22f0b463e7a5e579904dd6211a520321035526f7/skills/writing-plans/SKILL.md) · [Superpowers TDD at 22f0b46](https://github.com/obra/superpowers/blob/22f0b463e7a5e579904dd6211a520321035526f7/skills/test-driven-development/SKILL.md)
- **Harness evaluation.** AHEAD's public benchmark informs the use of known-answer cases, controlled settings, and repeatable trials. It describes how to evaluate an orchestrator. The source does not establish an ASTRA SDD procedure, so the engineering workflow above uses the published Spec Kit method. [AHEAD's orchestration benchmark](https://www.ahead.com/resources/measuring-trust-how-accurate-are-your-ai-agents/)
