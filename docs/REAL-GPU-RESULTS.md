# Milestone 03 — Real vLLM / GPU acceptance and queue-limit comparison

Measured November 6, 2026 (America/Los_Angeles). Raw timestamps are UTC. This is a small integration and overload experiment, not production-scale validation.

## What is now verified

- vLLM 0.32.0 served Qwen/Qwen2.5-0.5B-Instruct on one NVIDIA L4.
- Container image digest: `sha256:befccf0e7e4089aa23926bb6f887a85c0d46c2a99e6de5c5ffdf5cb7957c5b34`.
- Configured model revision: `7ae557604adf67be50417f59c2c2f167def9a775`.
- `/v1/models` reported `thesis-model`, the expected model root, and a 4096-token context limit.
- One direct prompt generated 36 output tokens in 0.385 seconds. This is one observation, not a throughput benchmark or cold-start measurement.
- A streaming request completed through the gateway with a terminal `[DONE]` marker. First nonempty text arrived in approximately 0.061 seconds for that request.
- An initial 40-request smoke burst completed 16 and rejected 24, without errors. This smoke used a two-second queue timeout and is separate from the matched comparison below.

The model was selected for low-friction integration. Generated answers were not evaluated for correctness; sample responses show that successful generation must not be confused with domain expertise or answer quality.

## Architecture actually tested

```mermaid
flowchart LR
  subgraph Pod[One private Runpod L4 Pod]
    A[Scheduled prompt runner] --> B[Gateway admission and FIFO queue]
    B --> C[Two downstream slots]
    C --> D[vLLM on loopback port 8000]
    D --> E[Qwen model on L4 GPU]
  end
```

The runner and gateway were executed inside the same Pod for this acceptance milestone. Their source files were copied from the local project; exported SHA-256 fingerprints match exactly. The laptop-to-Pod SSH tunnel is **not** implemented. The model API was bound to `127.0.0.1`; no public model HTTP/TCP port was configured. The account web terminal provided setup access.

Streaming responses return through the gateway to the runner. This is a request/response round trip, not a loop generating new prompts. Each downstream slot is held until response completion or failure.

## Controlled comparison

Both gateways used downstream concurrency 2, FIFO service, a 60-second queue timeout, and the same backend/model configuration. Only waiting-space capacity differed: 64 versus 5. Sixty-four spaces is effectively unbounded for each 40-request run. No request expired, retried, or was cancelled.

Each run offered 40 requests at 20 requests/second, alternating the two prompt classes in `prompt_load.py`, with `max_tokens=128`, `temperature=0`, and streaming enabled. The output limit is not a guarantee of actual output length. Three repeats were run in order baseline/bounded, bounded/baseline, baseline/bounded. Earlier smoke requests had already warmed the model and repeated prompts; cache state was not reset. This is not a cold-cache study.

Deadline: three seconds from actual client dispatch to completed stream. Client dispatch lag is recorded separately. All offered requests count in the deadline-success denominator.

| Outcome across three runs | 64 waiting spaces | 5 waiting spaces |
|---|---:|---:|
| Offered | 120 | 120 |
| Completed eventually | 120 | 54 |
| Rejected | 0 | 66 |
| Expired / transport errors | 0 / 0 | 0 / 0 |
| Completed within 3 seconds | 56 | 54 |
| Timely / offered | 46.7% | 45.0% |
| p95 completed-request latency | 5.582 s | 1.560 s |
| p95 completed-request first-text time | 5.398 s | 1.107 s |

Percentiles use nearest rank pooled across completed requests from all three repeats. They exclude rejected requests; the table reports rejections explicitly. Baseline timely counts were 20/18/18 per run; bounded counts were 18/18/18. Maximum observed dispatch lag was below 0.2 ms in these comparisons.

Per-class timely results: baseline short 31/60 and long 25/60; bounded short 29/60 and long 25/60. These are descriptive counts, not a fairness guarantee.

## Finding

The bounded queue reduced latency among accepted requests, but **did not improve timely completions over all offered work** in this experiment. It achieved 54 versus the baseline's 56, while rejecting 66 requests. Thus the earlier simulation's large deadline-success improvement does not transfer automatically to real inference.

The prototype works; a policy recommendation is not yet established. The result motivates investigating workload estimates, priorities, or deadlines instead of treating a fixed request-count limit as a sufficient decision rule.

## Evidence and limitations

Raw client results, gateway journals, final queue/counter snapshots, model identity, one direct response, source fingerprints, and a post-run vLLM metrics snapshot are in `results/real-gpu-2026-11-06/` (15 exported files, plus local checksum manifest).

All six matched trials account for 240 requests with no transport errors; all three gateways reported zero active requests and zero waiting requests after the workloads drained. Alongside the two single prompts and initial burst, the session exercised 282 offered requests in total (one direct, 41 through the smoke gateway, and 240 matched).

The export's decompressed JSON envelope SHA-256 is `ef1841ed2f0c0ed6eb4e05594a84c9a344c55a33dc30d4c42cedbd4b882404c7`. Local checks verified that fingerprint and exact gateway/client source hashes before any shutdown.

Limitations: one small model, one GPU, two repeating prompt contents, three short paired trials, no output-quality scoring, no reset of runtime cache state, and no tuning of the chosen concurrency. Both candidate policies use the same engine's internal scheduler; we have not implemented priority or deadline-aware engine scheduling. Engine metrics were captured after the runs, not as a per-policy time series, so they cannot establish per-policy GPU utilization or compute savings. A real inference engine has batching and internal waiting beyond our gateway queue.

Next: choose one application contract and policy hypothesis, collect a broader workload, and compare its usefulness and fairness against native serving behavior. Add a private laptop-to-GPU connection only if needed for the next iteration.

## Reproduction settings

Launch the backend using `deployment/start-vllm.sh` on a compatible Linux GPU host, or its equivalent private Runpod template (loopback host and no public ports). Start two instances of `admission_lab.gateway`, on ports 8081 and 8082, with concurrency 2, queue timeout 60, and queue limits 64 and 5. Run from the same host:

```sh
for r in 0 1 2; do
  ports="8081 8082"
  if [ "$r" = 1 ]; then ports="8082 8081"; fi
  for p in $ports; do
    python3 -m admission_lab.prompt_load --base http://127.0.0.1:$p \
      --requests 40 --rate 20 --max-tokens 128 \
      --out results-local/compare-$p-$r.json
  done
done
```

Host scheduling, cache state, and generation variability can change the numbers. Preserve configuration and per-request outcomes rather than expect exact replay of wall-clock measurements.
