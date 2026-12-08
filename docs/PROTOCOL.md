# Line protocol and receipts

Send one UTF-8 JSON object per line. Results and errors each occupy one line. A malformed request does not prevent reading later lines. Use the same process for operations on one active lease. Ordering of probe rows is the manifest ordering and lists of slot names are sorted.

| Operation | Request fields | Receipt |
|---|---|---|
| Open | `op: open`, `manifest` | `opened` or `refused`. A refused request leaves no partial installation. |
| Dispatch | `op: dispatch` | `dispatched` with token `wave`, `kind`, `slots` and `cost`, or `ready` if all slots have acknowledged. Repeating a pending dispatch returns the same wave. |
| Acknowledge | `op: ack`, `wave`, optional `deferred` | `applied` with acknowledged installed slots and one `rows` entry per probe. For a repeated last acknowledgment, use the same token and deferral. |
| Inspect session | `op: status` | Idle, current lease status, or its terminal receipt. |
| Cancel | `op: cancel` | `canceled` with the ordered `restores`, each naming its host, the resulting installed slots and probe readings. Wait for a pending dispatch acknowledgment before canceling. |
| Commit | `op: commit` | `committed` after all slots have acknowledged. |

An invalid operation leaves the existing lease and outstanding wave unchanged. An ended lease permits opening a fresh manifest in the same process. The offline `inspect` input is `{ "manifest": ..., "installed": [...] }`. To use `verify`, send `{ "manifest": ..., "events": [...] }`, pairing the manifest with the `events` output from its `run` replay. The verifier observes the supplied history; it does not fabricate unobserved hardware acknowledgments.

Replay `cancel_after` identifies a count of applied acknowledgments (`0` cancels immediately after opening). When supplied, `defer` is used on the first scatter that names the slot. This is a fixture driver for recorded events. The operator and release planner do not have advance access to that driver field.
