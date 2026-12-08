# Mixed Kernel Rollout project design

- Domain: AI Infra 与底层算法
- Scale: small
- Scenario: a CPU-serving release engineer verifies parity in a rack while old and new quantized kernels temporarily coexist.

## Modules

| Module | Operator action | Entry | Core files | Tests |
|---|---|---|---|---|
| M1 Calibration | Read rack probes and resolve mixed measurements | `python3.11 -m kernel_rollout inspect` | `kernel_rollout/calibration/schema.py` `kernel_rollout/calibration/parity.py` | `tests/test_calibration.py` |
| M2 Planning | Determine wave availability and construct an executable return itinerary | `python3.11 -m kernel_rollout run` | `kernel_rollout/planning/topology.py` `kernel_rollout/planning/policy.py` | `tests/test_planning.py` |
| M3 Control | Acknowledge, cancel and commit with a live lease | `python3.11 -m kernel_rollout session` | `kernel_rollout/control/session.py` `kernel_rollout/control/playback.py` `kernel_rollout/control/receipts.py` | `tests/test_control.py` |
| M4 Inspection | Audit exact snapshots and actual control receipts | `python3.11 -m kernel_rollout verify` | `kernel_rollout/inspection/routes.py` `kernel_rollout/inspection/transcript.py` | `tests/test_inspection.py` |

Calibration owns schema validation and reads the installed bitset. Planning owns host topology and movement between snapshots. The operation desk passes the actual snapshot and remaining control envelope to planning and publishes operation receipts. Inspection independently consumes the same public manifest and transcript. It uses public schema types and no release-planner implementation.

## Boundary checks

| TRAP | Event | Operational consequence | Invariant | Location | Test |
|---|---|---|---|---|---|
| TRAP-41 | Probe reaches a band endpoint | Endpoint remains eligible | The band is inclusive | `kernel_rollout/calibration/parity.py` | `tests/test_calibration.py::TestCalibration::test_inclusive_bands` |
| TRAP-42 | Individual host restore has the wrong sign | Valid return needs a different first host | Every restore preserves the observed band | `kernel_rollout/planning/policy.py` | `tests/test_planning.py::TestPlanning::test_restore_uses_safe_host_order` |
| TRAP-43 | Previous lease reused the rack name and manifest | Stale acknowledgment could change a new lease | Wave identity binds the opening | `kernel_rollout/control/session.py` | `tests/test_control.py::TestControl::test_stale_ack_for_reopened_manifest_is_rejected` |
| TRAP-44 | Transcript claims a correct in-band reading with the wrong units | External audit detects numerical disagreement | Audit reads the original calibration | `kernel_rollout/inspection/transcript.py` | `tests/test_inspection.py::TestInspection::test_wrong_reading_is_reported` |

Physical restore proceeds by hosts, and no pending scatter can be canceled before its actual result. The reported active set must follow the acknowledgment envelope. The CLI supports live interaction and a reproducible transcript driver via one desk implementation.
