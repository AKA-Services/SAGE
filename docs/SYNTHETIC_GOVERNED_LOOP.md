# SYNTHETIC governed-loop proof

This document records a reproducible **SYNTHETIC** demonstration of SAGE verified governed completion on a fictional ticket. It is **not live production autonomy**, not a supervised live Gage/Codex run, and not a production capability claim.

The proof extends the existing personal kernel: typed policy, operator-only approval, SQLite receipts, restart/replay, and Gage-shaped evidence assessment. It adds ticket intake, scoped principal authentication, and lease binding for issues [#12 AK-05](https://github.com/AKA-Services/SAGE/issues/12), [#14 AK-07](https://github.com/AKA-Services/SAGE/issues/14) and [#16 AK-10](https://github.com/AKA-Services/SAGE/issues/16).

## Reproduce

```sh
python -m pytest -q tests/unit/test_synthetic_governed_loop.py
python -m apps.personal.synthetic_demo
python scripts/synthetic_governed_loop.py
```

Static fixtures live in `tests/fixtures/synthetic-loop/`. The demo uses a disposable SQLite ledger and never contacts a provider, downloads a Gage binary, or reads personal or employer data.

## Fictional ticket

| Field | Fixture value |
| --- | --- |
| Ticket | `synth-ticket-001` / `synth-ticket-002` |
| Objective | Source-linked brief of fictional Northwind garden watering notes |
| Context | Reviewed `seem.packet.v1` fixture `synthetic-loop` |
| Principal | `synth-principal` / worker `synth-worker` |
| Routing label | `garden-ops` (recorded, never treated as authorization) |

## Steps, expected results, verified results

| Step | Expected | Verification |
| --- | --- | --- |
| Intake the same correlation twice | Dispatch once; source date and priority preserved | Ticket receipt `dispatch_count=1` |
| Bind principal + lease | One active lease; duplicate assign returns the same lease | `synthetic_leases` row count stays 1 |
| Preview | Allow and store the source list | Governed receipt `allow` / `verified` |
| Forbidden `publish` | Deny with no brief | Governed receipt `deny` / `denied` |
| Authorized `save-brief` | Ask and pause | Ticket remains `incomplete` |
| Operator approval of the exact action ID | Execute once | Events `ask`, `approved`, `verified` |
| Matching Gage observation | Accept completion | Ticket `complete` |
| Restart / fresh process inspect | Reconstruct the same completion receipt | `python -m apps.personal.synthetic_loop inspect-ticket` |
| Worker claims `complete` while the tool observation `is_error=true` | Reject | `status=rejected`, `reason=tool-error-conflicts-with-claim`, ticket stays `incomplete` |
| Missing evidence or result-hash mismatch | Reject | `missing-evidence` or `result-digest-mismatch` |
| Wrong principal, stale generation, revoked or expired lease | No write | Submission or approval raises; pending brief stays absent |

## Fabricated-completion rejection

The worker submits a completion claim asserting success. The authoritative observation is a Gage-shaped envelope whose `is_error` flag is true. SAGE does not take the claim as authority. The verifier records a non-accepted completion receipt with an auditable failure reason and leaves the ticket incomplete.

## Limitations

- Principal tokens are local fixture secrets hashed in the operator ledger. They are not a remote identity provider.
- Gage observations are operator-projected synthetic envelopes with the existing 0.8.0 fixture pins. No Gage binary is downloaded or executed.
- Approval remains an operator action on the local ledger. The worker cannot self-approve.
- Routing labels, chat summaries and worker completion claims are not authorization or success evidence.
- GPS / MOHID Package A contracts are unchanged.
