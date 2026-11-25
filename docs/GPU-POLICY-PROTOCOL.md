# Real-vLLM pet-policy protocol

Prepared November 24, 2026, before policy outcomes. This file specifies a short real-inference diagnostic, not validation of ten/fifteen-minute business targets.

## Fixed comparison

- Backend: existing private Runpod L4, pinned vLLM 0.32.0 and Qwen2.5-0.5B-Instruct revision from the original POC.
- Policies: FIFO, priority, aging, deadline escalation. Model runtime settings remain fixed. Policies operate in the gateway, not inside vLLM.
- Four seeded traces (seeds 0–3), 96 requests per trace. Each policy sees the same trace within each seed. Policy order rotates so each occupies every run position once: 16 trials, 1536 measured offers.
- Trace uses the first 96 arrivals of `pet-pharmacy-v1` with nominal customer share 60%. This is a prefix of its normal-arrival phase, not the full simulated burst schedule.
- Arrival scale 0.01: nominal five-second interarrival spacing becomes 50 ms (20 requests/s). Staff budget becomes 3 s, aging interval 4.5 s and urgent window 0.6 s. Inference itself is NOT scaled. Routine nine-second wait exceedances are short-run diagnostics, not a claim about a fifteen-minute deployment SLA.
- Each gateway has two outstanding backend slots, 128 waiting spaces and 120 s queue timeout. Only one gateway has workload at a time. No retries, eviction or running-request preemption. The large queue intentionally removes admission-capacity differences for a finite 96-offer run.
- Warm up all 36 class/input/output/template combinations once, with two simultaneous requests. Subsequent cache state is not reset; rotating order mitigates but does not eliminate history effects.
- Generation settings: temperature 0, short requested output limit 32 tokens, long limit 128. Actual token counts and finish reasons are recorded from stream usage chunks; output limits do not imply realized length.

## Measurements

Per request: class, input/output category, scheduled time, actual dispatch lag, gateway wait, first nonempty text time, complete-stream latency, outcome, generated text, actual prompt/completion usage and finish reason. Staff completion is scored against the original planned client deadline including dispatch lag; gateway budget is relative to server receipt.

Per trial: class summaries, final idle snapshot, vLLM metrics before and after, workload fingerprint. The full raw records permit paired analysis. Tail quantiles from small classes have high variability; do not claim statistical significance or universal optimality from this diagnostic.

Source hashes, hardware, model identity, timestamps, ordered trials and warmup results must be saved. All outcomes count, including rejected/expired/error requests. Model quality is outside scope. No user/patient data or live retrieval is involved.

## Run and stop

From the staged repository on the GPU host:

```sh
python3 -m admission_lab.gpu_policies --requests 96 --repeats 4 \
  --arrival-scale 0.01 --out results-local/real-gpu-pet
```

Output directories must be new/empty. The runner closes its gateway servers on completion/failure, but does NOT stop the cloud GPU. Export and checksum-verify evidence before stopping the Pod. The container disk is temporary; stopping it clears remote files. Cloud runtime remains within the previously agreed $50 project ceiling.

`--fixture` explicitly labels a local protocol test and bypasses the GPU check. It must not be used to produce or label real-inference findings.
