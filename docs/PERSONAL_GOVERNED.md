# Personal alpha governed submission

SAGE accepts one typed action from a worker and decides whether to render a local result. The operator selects the reviewed SEEM packet and assigns a worker ID and task ID. The worker supplies the operation, capability and resource. The operator runs the broker with a private ledger and passes only reviewed context and its digest to the worker. Use a trusted operator account and a private directory for SQLite, its journal files and any exported receipts.

Use the [engineering method](ENGINEERING_METHOD_V1.md) for personal assignments.

## Submit and decide

Pass one UTF-8 JSON action of at most 4 KiB to the operator-side command over stdin. This example requests a brief. Replace the placeholder with the SHA-256 of the validated packet serialized as UTF-8 JSON with sorted keys, compact separators and the SEEM field aliases. SAGE derives the same digest from the operator's packet.

```json
{
  "schema": "sage.action.v1",
  "operation": "save-brief",
  "capability": "store-brief",
  "resource": {
    "kind": "ledger-brief",
    "packet_sha256": "<canonical packet SHA-256>"
  }
}
```

```sh
python -m apps.personal --db operator/sage.sqlite3 submit reviewed-packet.json \
  --worker fixture-worker --task fixture-task < action.json
```

| Operation | Capability | Resource kind | Decision |
| --- | --- | --- | --- |
| `preview` | `read-sources` | `reviewed-packet` | Allow and store the source list in the ledger. |
| `save-brief` | `store-brief` | `ledger-brief` | Ask and show the proposed brief with its action ID. |
| Other well-formed combinations or mismatched packet references | | | Deny and record the decision without a result. |

The packet must match the reviewed project schema and note digests. Invalid packets, invalid actions, and unknown contract versions stop before a run is recorded. Keep the source manifest under operator control. Note digests verify content consistency.

Review the entire pending receipt before approving. Its action ID binds the policy version, operator-assigned worker and task IDs, the reviewed packet digest, and the exact normalized operation, capability and resource. Changes to any of those inputs produce a different action ID, so any required approval starts fresh.

```sh
python -m apps.personal --db operator/sage.sqlite3 inspect-action "$action_id"
python -m apps.personal --db operator/sage.sqlite3 approve-action "$action_id"
```

The brief is a SQLite value. A single transaction contains the decision or approval, result, and verification event. On a verification or persistence error, the transaction rolls back. Inspection verifies the stored packet, action ID, policy, ordered events and reconstructed brief. Repeating a submission or approval returns the same verified receipt without recording another effect. The ledger remains trusted operator state. Export happens after commit, and inspection can recover a receipt if delivery fails.

## Isolation evidence and limits

```sh
python -m unittest discover -s tests/unit -p test_personal_governed.py -v
```

The Linux fixture uses user, mount, PID, IPC, UTS and network namespaces. It tries `unshare` with Bubblewrap, and tries Bubblewrap directly if the host denies `unshare`. It runs a fixed Python fixture with read-only system Python and library mounts, a cleared environment, and only standard streams. The fixture confirms that its network namespace differs from the operator's, the synthetic operator database and credential files are absent, and the operator environment and extra descriptors are absent. The trusted test harness forwards the worker's stdout to the submission command. A valid Ask stays pending and an approval-shaped message is rejected. A Linux host with both tools must establish the boundary for the fixture to pass.

This proof covers the fixed fixture. Before an unattended worker runs, its launcher still needs a reviewed filesystem, process and network boundary, bounded delivery with a timeout, and an operator-owned mapping from the submission channel to the worker and task. The command's submission schema alone cannot confine a process or authenticate a worker. The operator account owns approval and storage. Keep the full CLI, ledger, operator credentials and approval channel outside the worker.

## SEEM compatibility

The reviewed SEEM baseline accepts `sage.receipt.v1` and checks its v1 run-ID formula. Continue using the original smoke and operator CLI for that exchange. Governed receipts use `sage.governed-receipt.v1` and their own action ID. Governed capture requires a reviewed SEEM change. Keep the original receipt validation in place until that change is available.

## Offline Gage evidence

An operator can assess a completion claim after SAGE verifies a governed action. Keep the native session and call IDs in the operator's task mapping. Review the Gage export against that mapping before projecting one observation into the 4 KiB envelope below. The pin covers the verified Linux Gage 0.8.0 Codex fixture source and binary archive. [Gage release source](https://github.com/gageml/gage/tree/e9973b3db0f64ef346df502bbe807bbd6b4e0cca).

```json
{
  "schema": "sage.gage-evidence.v1",
  "gage_version": "0.8.0",
  "gage_release_commit": "e9973b3db0f64ef346df502bbe807bbd6b4e0cca",
  "gage_archive_sha256": "c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0",
  "driver": "codex",
  "action_id": "<governed action ID>",
  "governed_receipt_sha256": "<SHA-256 of canonical governed receipt JSON>",
  "claim": "complete",
  "observation": {
    "session_id": "<Gage tool row session ID>",
    "call_id": "<correlated native tool call ID>",
    "observed_at": "<native tool-result timestamp with timezone>",
    "is_error": true,
    "output_sha256": "<SHA-256 of the observed tool output as UTF-8>"
  }
}
```

Calculate the governed receipt digest over sorted, compact UTF-8 JSON, using the same serialization as the packet digest. Project the assistant's statement to `complete` or `incomplete` and take `is_error` and the output from the tool row independently. The call ID and timestamp come from the matching native result. The envelope contains IDs and hashes rather than transcripts, arguments or raw output. SAGE trusts the operator's provenance check of the export.

```sh
python -m apps.personal --db operator/sage.sqlite3 record-evidence "$action_id" evidence.json \
  --session "$expected_session" --call "$expected_call"
python -m apps.personal --db operator/sage.sqlite3 inspect-evidence "$action_id"
```

SAGE accepts completion only when the governed receipt still verifies, the observation reports success, and its output digest matches the stored brief or source list. An observation must occur between governed verification and import. A malformed, misbound, stale or future-dated submission exits 1. A recorded assessment without acceptance, including missing evidence or a claim contradicted by a tool error, exits 2 and prints the receipt. Acceptance exits 0.

The operator ledger pins each observed session and call to one governed action. Reimporting the same normalized observation is idempotent. A second distinct observation for the same binding records a conflict and blocks acceptance. Inspection reconstructs the evidence receipt from the governed result and the ordered, hash-checked evidence records. The stored import time makes replay stable across restarts. These records assess completion separately from the existing Allow, Ask and Deny decisions. The importer reads the bounded JSON file and makes no provider calls.

The SYNTHETIC three-session visibility prototype for non-Codex harnesses is documented in [PERSONAL_GAGE_VISIBILITY.md](PERSONAL_GAGE_VISIBILITY.md). It uses Gage-shaped fixture projections only and does not widen this 0.8.0 Codex envelope.

The [SYNTHETIC governed-loop proof](SYNTHETIC_GOVERNED_LOOP.md) binds a fictional ticket, scoped principal and lease to this kernel, then rejects a fabricated completion claim when the observation shows a failed tool call, missing evidence or a hash mismatch. That proof is a fixture demonstration, not live production autonomy.

## T3 interfaces and ownership

| Surface | Reusable T3 interface | SAGE responsibility |
| --- | --- | --- |
| Launch and worktree | `t3_thread_launch` can select a repo with `workspaceStrategy.repositories`. `t3_worktree_status` reports the attached checkout and branch. | Pin the intended repository and source revision and bind any worker submission to an explicit task. |
| Delegation | `orchestrator_capabilities` reports available provider options. `delegate_task` creates a child and returns a task ID. `task_cancel` cancels a child. | Choose the allowed scope and inspect the returned proposal. Child results are evidence for evaluation. |
| Session continuity | `t3_thread_read` supports incremental reads. `t3_thread_wait` waits for a run and can include delegated work. | Reconstruct the proposal, authorization and result from the ledger. Apply data-minimization rules before exporting session references. |
| Scheduled work | `list_scheduled_tasks` inspects existing schedules. `schedule_task` creates or updates timed work. | Gate each submitted action on current trusted evidence and policy. The alpha has no scheduled execution. |
| MCP | `t3_mcp_servers_read` inspects configured servers. `t3_mcp_server_update` manages environment and project configuration. | Treat MCP exposure and credentials as operator configuration. Any future adapter must enforce the same resource and capability limits. |
| Workflows | The visible tool surface exposes workflow linkage and `t3_workflow_stop` for an active Claude workflow. | Workflow execution remains unverified for this alpha. A workflow's outputs would enter through the same constrained submission. |
| Monitoring | `pull_request_read`, `ci_logs` and `watch_pull_request` show change and check state. | Record the exact revision and verification evidence. The operator retains the approval and merge decisions. |

Skills guide the worker. A future reviewed selection can pin a skill's canonical ID, version, source and content SHA-256. Capability hints from a skill can help constrain a proposed action. The trusted policy and operator-held task context determine authority.
