# SYNTHETIC three-session Gage visibility

This note covers the isolated prototype for [AK-03](https://github.com/AKA-Services/SAGE/issues/10) and [AK-06](https://github.com/AKA-Services/SAGE/issues/13). Gage stays an upstream observation tool. SAGE does not rebuild Gage, download Gage binaries, or treat a transcript claim as authorization or completion.

All records in this prototype are **SYNTHETIC**. They are not live host observations, employer histories, or credentials.

## What is preserved

The existing importer in `apps/personal/gage_evidence.py` still accepts only `sage.gage-evidence.v1` with:

- `gage_version` `0.8.0`
- `gage_release_commit` `e9973b3db0f64ef346df502bbe807bbd6b4e0cca`
- `gage_archive_sha256` `c0e33718a97076ae146e4d14dac769cafda28a152106239c64c886ed09ec85f0`
- `driver` `codex`
- observation keys `session_id` and `call_id`

Cross-harness visibility lives in `apps/personal/gage_visibility.py` and the fixture `tests/fixtures/personal/SYNTHETIC_three_session_visibility.json`.

## Correlation

Each SYNTHETIC session is correlated by `(session_id, tool_call_id)`.

| Source | Native tool-call field | SAGE correlation field |
| --- | --- | --- |
| Gage 0.8.0 `tool_use` projection | `id` | `tool_call_id` |
| Local 0.5.1 observation stand-in | `call_id` | `tool_call_id` |
| Existing `sage.gage-evidence.v1` envelope | `call_id` | `call_id` |

The three SYNTHETIC harnesses are `claude-code`, `grok-build`, and `antigravity`. Codex records are out of scope for this three-session set.

## Schema delta: pinned offline 0.8.0 vs local 0.5.1

| Field | Pinned offline Gage 0.8.0 fixture | Local 0.5.1 observation stand-in |
| --- | --- | --- |
| Version pin | `0.8.0` at `e9973b3` | `0.5.1`; `gageml/gage` has no published `0.5.1` tag |
| Tool id | `id` | `call_id` |
| Error flag | `is_error` | `error` |
| Result time | `result_timestamp` | `timestamp` |
| Output digest | `output_sha256` | `output_digest` |
| SAGE v1 import | Codex + 0.8.0 only | Rejected by `sage.gage-evidence.v1` |

Compatibility is fail-closed unless a 0.5.1 record uses the documented stand-in schema and every correlation field maps. A 0.5.1 payload labeled as a 0.8.0 projection is rejected.

This isolated run did not inspect a live Gage install. The 0.5.1 rows are a documented compatibility stand-in, not a host inventory.

## Fail-closed rules

Visibility is not `visible` when any in-scope session has missing evidence, unverified provenance, or a failed tool call against a `complete` claim. Employer-tagged and otherwise out-of-scope records are excluded and force `excluded-out-of-scope`. Duplicate `(session_id, tool_call_id)` pairs fail closed. Receipts keep IDs and hashes; they omit transcripts and raw tool output.

## Open dependencies before live host binding

- Explicit authorization to inspect authorized personal harness roots.
- Confirmation of the live Gage version and interface against the pinned 0.8.0 archive.
- A reviewed driver or operator projection for harnesses Gage 0.8.0 does not natively read (`grok-build`, `antigravity`).
- AK-05 worker/task binding, then a supervised AK-06 live receipt. This prototype does not bind live sessions.
