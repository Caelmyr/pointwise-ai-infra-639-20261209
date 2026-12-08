# Mixed Kernel Rollout

The release desk coordinates quantized CPU inference kernels on a serving rack. It reads a rack manifest with signed calibration probes and emits receipts for each dispatched wave, the rack that actually acknowledged it, and the final commit or host restores. An offline inspector takes a snapshot of installed slots and reads the original calibration measurements. A separate verifier checks an observed receipt trail against those measurements.

The project uses Python 3.11 and the standard library. Run these from the repository root.

```sh
python3.11 -B -m kernel_rollout run < fixtures/ordinary.jsonl
python3.11 -B -m kernel_rollout inspect < fixtures/snapshot.jsonl
python3.11 -B -m kernel_rollout session
python3.11 -B -m unittest discover -s tests -v
```

`run` replays one independent rollout per input line through the same operation handlers as `session`. Start each replay with a `manifest`, and optionally provide `defer` and `cancel_after`. For live operations, see [the wire contract](docs/PROTOCOL.md). Calibration units and the control limits are in [the rack manifest specification](docs/MANIFEST.md).
