# Personal alpha governed submission

SAGE accepts one typed action from a worker and decides whether to render a local result. The operator selects the reviewed SEEM packet and assigns a worker ID and task ID. The worker supplies the operation, capability and resource. The operator runs the broker with a private ledger and passes only reviewed context and its digest to the worker. Use a trusted operator account and a private directory for SQLite, its journal files and any exported receipts.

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

The Linux fixture uses user, mount, PID, IPC, UTS and network namespaces with `unshare` and Bubblewrap. It runs a fixed Python fixture with read-only system Python and library mounts, a cleared environment, and only standard streams. The fixture confirms that its network namespace differs from the operator's, the synthetic operator database and credential files are absent, and the operator environment and extra descriptors are absent. The trusted test harness forwards the worker's stdout to the submission command. A valid Ask stays pending and an approval-shaped message is rejected. Run the fixture on a Linux host with both tools and working namespaces for isolation evidence. If namespace creation is unavailable, a skip leaves the isolation gate open.

This proof covers the fixed fixture. Before an unattended worker runs, its launcher still needs a reviewed filesystem, process and network boundary, bounded delivery with a timeout, and an operator-owned mapping from the submission channel to the worker and task. The command's submission schema alone cannot confine a process or authenticate a worker. The operator account owns approval and storage. Keep the full CLI, ledger, operator credentials and approval channel outside the worker.

## SEEM compatibility

The reviewed SEEM baseline accepts `sage.receipt.v1` and checks its v1 run-ID formula. Continue using the original smoke and operator CLI for that exchange. Governed receipts use `sage.governed-receipt.v1` and their own action ID. Governed capture requires a reviewed SEEM change. Keep the original receipt validation in place until that change is available.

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

Skills guide the worker. A future reviewed selection can pin a skill's canonical ID, version, source and content SHA-256. Capability hints from a skill can help constrain a proposed action. The trusted policy and operator-held task context determine authority. Gage observations are advisory evidence. A future integration needs SAGE's own task, worker, proposal, decision, verification and receipt correlation. The Gage runtime experiment remains unverified here.
