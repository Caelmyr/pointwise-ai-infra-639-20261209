# Operator checks

Use `fixtures/ordinary.jsonl` for the routine cases. It includes a completed deployment and a deployment canceled with kernels installed, followed by the restore receipt. `fixtures/snapshot.jsonl` punches out a known rack snapshot for independent calibration. See `fixtures/README.md` for other small rack manifests.

When the receipt stream reports an invalid line, retry the request with the same unresolved wave identifier and the true hardware acknowledgment. A dispatch receipt is not evidence of deployment. Before opening the next manifest, obtain a terminal receipt for the existing lease. The CLI process owns one desk; a new process starts with an idle desk.
