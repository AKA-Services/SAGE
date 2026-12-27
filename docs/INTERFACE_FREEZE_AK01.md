# AK-01 interface freeze

**Issue:** [AK-01 #9](https://github.com/AKA-Services/SAGE/issues/9)  
**Accepted baseline:** `main` @ `64c85bc` (`64c85bcb71bf146e61903f704e94308708a9ebc4`), [PR #8](https://github.com/AKA-Services/SAGE/pull/8)  
**Target:** SAGE v1.0 Rev B acceptance criteria on the open AK issues named below  
**Authority:** This note records the accepted personal interfaces. It does not merge pending PRs, authorize live host binding, or change GPS / MOHID contracts.

AK-01 asked for an inventory of exact reviewed revisions, a distinction between accepted baseline and pending changes, and a freeze of the architecture interfaces later AK work must extend rather than reimplement.

## Three layers

| Layer | What it is | Merge / execution status |
| --- | --- | --- |
| Accepted `main` | Personal contracts pinned at `64c85bc` after PR #8 | Human-merged. This is the freeze. |
| Synthetic prototype PRs | Isolated fixtures for AK-03/05/06/07/09/10/12 | Open PRs [#17](https://github.com/AKA-Services/SAGE/pull/17)–[#20](https://github.com/AKA-Services/SAGE/pull/20). Awaiting the human merge gate. Not accepted baseline. |
| Owner-gated live host binding | Authorized harness roots, authenticated workers, live Gage/session observation, metered model runs, polling, and writeback | Requires explicit owner authorization after the relevant synthetic or review gate. Not present on `main`. |

A green synthetic PR does not close a live acceptance criterion. A transcript claim, routing label, or chat summary is not authorization or completion.

## Frozen personal interfaces at `64c85bc`

These versions are accepted. Later work must pin them or introduce a new versioned contract. Silent field changes are out of scope.

| Interface | Pin | Accepted behavior on `main` |
| --- | --- | --- |
| `personal.policy.v1` | `apps/personal/control.py` | Original operator CLI. Preview maps to Allow. `save-brief` maps to Ask. Other operations Deny. Receipt schema `sage.receipt.v1`. Run ID binds policy, packet digest, and operation. |
| `personal.governed.v1` | `apps/personal/governed.py` | Submission-only policy. Action ID binds policy, operator-assigned worker ID, task ID, packet digest, and the normalized action. Approval remains operator-only. |
| `sage.action.v1` | governed submission, 4 KiB | Typed `operation`, `capability`, and `resource` (`kind` + `packet_sha256`). Unknown versions fail closed before a run exists. |
| `sage.governed-receipt.v1` | governed inspect/replay | Decision, state, ordered events, and reconstructed brief when verified. Repeating submit or approve returns the same receipt. |
| `sage.gage-evidence.v1` | Gage **0.8.0**, release `e9973b3db0f64ef346df502bbe807bbd6b4e0cca`, archive SHA-256 `c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0`, driver `codex` | Operator-projected observation bound to a verified action, native session ID, and tool call ID. Envelope holds IDs and hashes, not transcripts. Completion is a separate assessment from Allow / Ask / Deny. Evidence receipt schema `sage.gage-evidence-receipt.v1`. Policy label `personal.gage-evidence.v1`. |

Accepted limits that later AK work must keep visible:

- Worker and task IDs are operator-assigned labels. They are not authenticated principals.
- The Linux namespace fixture proves one fixed worker submission. Unattended launch, filesystem/process/network confinement, and operator-owned session mapping remain later gates.
- Gage import is operator-reviewed and offline. `main` has no live harness-root scanner and no non-Codex driver.
- SEEM still consumes `sage.receipt.v1`. Governed capture needs a reviewed SEEM change.
- GPS / MOHID E01 remains accepted at PR #6 / `3b8e816`. E02 #3 and E03 #4 stay open and unimplemented.

## Mapping to SAGE v1.0 Rev B criteria

Each row states what `main` already freezes, what the open synthetic PR proposes, and what still needs owner-gated live binding.

| Issue | Rev B target | Accepted `main` @ `64c85bc` | Synthetic prototype (pending merge) | Owner-gated live host binding |
| --- | --- | --- | --- | --- |
| [AK-03 #10](https://github.com/AKA-Services/SAGE/issues/10) | Inventory authorized session-evidence coverage; unique IDs, duplicates, missing/inaccessible sources, version differences; native correlation keys; compare live interface to the disposable fixture. | One pinned Gage 0.8.0 Codex fixture envelope. Operator supplies expected session and call IDs. No authorized-root inventory. | [PR #17](https://github.com/AKA-Services/SAGE/pull/17) @ `02c83316f02df27b4a2512d511245f60d19e03c5`: synthetic three-session visibility across `claude-code`, `grok-build`, and `antigravity`. Leaves `sage.gage-evidence.v1` unchanged. | Read-only inspection of authorized personal harness roots. Confirm live Gage version/interface. Private inventory stays in authorized storage. No scanner install or bulk export from the first wave. |
| [AK-05 #12](https://github.com/AKA-Services/SAGE/issues/12) | Authenticated principal; scoped action and context digest; preview/propose/inspect vs operator-only authorization; Ask pending; Deny mismatch; approval not reusable across actor/action/context; revocation, replay, least privilege. | `personal.governed.v1` binds operator-assigned worker/task, packet digest, and exact action. Operator CLI owns `approve-action`. Mismatched packet Deny. Replay returns the same receipt. Worker identity is not authenticated. | [PR #18](https://github.com/AKA-Services/SAGE/pull/18) @ `44b72b516dc5bf995d206be50723722a262d81dd`: synthetic scoped principal, lease, generation, and revocation on a fictional ticket. | Explicit identity/policy authorization. Local isolated test first. Remote access and real grants separately approved. |
| [AK-06 #13](https://github.com/AKA-Services/SAGE/issues/13) | Provider-neutral link from an authorized live session/tool call to a SAGE action and receipt. Evidence observes; it does not authorize or complete. Reject invented success, duplicates, stale/mismatched/cross-worker evidence. | `sage.gage-evidence.v1` correlates action ID, governed receipt digest, session ID, call ID, timestamps, tool error flag, and output digest against the stored brief. Fabricated completion against a tool error is rejected. Fixture is Gage 0.8.0 Codex, not a live source. | [PR #17](https://github.com/AKA-Services/SAGE/pull/17) extends synthetic correlation to three non-Codex harness labels. Does not prove a live adapter. | Depends on AK-03 and AK-05 plus explicit live source/run authorization. Supervised benign run, controlled failure, independent review. |
| [AK-07 #14](https://github.com/AKA-Services/SAGE/issues/14) | One ticket intake and completion contract: ticket reference, reviewed context revision, scopes, bounds, lease/idempotency, allow/ask/deny, independently verified outcome, replayable receipt. Routing labels are not authorization. | Personal packet + governed action + receipt. No ticket schema, lease, or GitHub issue mapping. | [PR #18](https://github.com/AKA-Services/SAGE/pull/18): synthetic ticket intake, unique lease, single dispatch, preserved source date/priority. | Disposable fixture until live run is approved. Real writeback needs separate permission and AK-05/AK-06 validation. |
| [AK-09 #15](https://github.com/AKA-Services/SAGE/issues/15) | Matched route evaluation; frozen packets and independent scoring; report outcome, time, cost when observable, retries, intervention, uncertainty; least-cost route that meets verified quality; unknown telemetry stays unknown. | No route-evaluation harness on `main`. Governance remains independent of model choice. | [PR #19](https://github.com/AKA-Services/SAGE/pull/19) @ `1a61ff0415d86242aea04cf9debccc507e4bd5f1`: offline matched synthetic route-evaluation harness. No live or metered runs. | Offline fixture first. Metered or production runs separately approved. No automatic model-setting changes. |
| [AK-10 #16](https://github.com/AKA-Services/SAGE/issues/16) | One reproducible nonconfidential governed-loop demonstration; fabricated completion fails; distinguish synthetic, supervised live, and production. | Accepted kernel can run the original SEEM smoke and the Gage fixture, including rejection of a completion claim that conflicts with a tool error. No ticket-to-worker demo artifact on `main`. | [PR #18](https://github.com/AKA-Services/SAGE/pull/18): synthetic governed-loop proof with fabricated-completion rejection. | Live demonstration needs separate permission. If live integration is not ready, the documented synthetic fallback is the allowed path. |
| [AK-12 #11](https://github.com/AKA-Services/SAGE/issues/11) | Read-only queue monitoring: authorized status, idle/active/blocked/unknown, three successive manual checks, exceptions once, no interrupt or duplicate launch, no success inferred from chat summary. | No queue-monitor contract on `main`. T3 surfaces in the governed runbook are inspection notes, not an accepted monitor. | [PR #20](https://github.com/AKA-Services/SAGE/pull/20) @ `8e948c42c2d2b9d3b837d29c7ddee54b99920a77`: isolated read-only synthetic monitor. Polling/event schedule deferred. | First wave is inspect-and-propose only. A later polling schedule needs its own approval. No worker dispatch or external message from this ticket. |

Open synthetic PRs [#17](https://github.com/AKA-Services/SAGE/pull/17)–[#20](https://github.com/AKA-Services/SAGE/pull/20) reported green GitHub Actions (`clean-bootstrap`, `quality`, `secrets`) on the heads listed above. That evidence supports review of the prototypes. It does not move those interfaces onto the accepted baseline until the owner merges.

## Freeze rules for later AK work

1. Extend `personal.policy.v1`, `personal.governed.v1`, `sage.action.v1`, `sage.governed-receipt.v1`, and `sage.gage-evidence.v1`. Do not reimplement Allow / Ask / Deny, receipt replay, or Gage completion assessment.
2. Keep evidence, authorization, and completion as separate records. Gage observes. The operator approves. SAGE verifies.
3. Treat PRs #17–#20 as pending synthetic proposals until the human merge gate.
4. Keep live host binding, credentialed identity, metered model calls, scheduled polling, and ticket writeback behind explicit owner authorization.
5. Leave GPS / MOHID E02 and E03 on their own Package A issues. Personal AK work does not satisfy those gates.

## Smallest next action

Independent review of this freeze against `main` @ `64c85bc` and the exact heads of PRs #17–#20. After that review, the owner can merge, request a bounded repair, or authorize the next live gate. This note is not a self-review of AK-01 and does not close #9.
