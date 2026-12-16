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
