# Real GPU pet-policy comparison

November 24, 2026. **16 real-vLLM trials, 1,536 measured requests, all completed without rejection, expiry, or errors.** Each policy received the same four seeded traces, 96 requests per trace. All 36 warmup requests completed separately. The 58 exported files passed an end-to-end SHA-256 check before the cloud Pod was stopped.

## Finding

Strict customer priority improved early customer responsiveness but missed every staff completion deadline. Deadline escalation recovered some staff deadlines at a customer responsiveness cost. Aging affected the customer tail without improving early responsiveness in this short experiment. These are measured tradeoffs, not a universal policy ranking.

| Gateway policy | Customer first text within 2 s / offered | Staff finished within 3 s / offered | Mean of four customer p95 first-text times | Routine queue waits over 9 s / offered |
|---|---:|---:|---:|---:|
| fifo | 29/231 (12.6%) | 11/76 (14.5%) | 13.69 s | 29/77 |
| priority | 65/231 (28.1%) | 0/76 (0.0%) | 6.74 s | 73/77 |
| aging | 65/231 (28.1%) | 0/76 (0.0%) | 13.79 s | 73/77 |
| deadline | 51/231 (22.1%) | 30/76 (39.5%) | 13.75 s | 73/77 |

The p95 column is the arithmetic mean of four trial p95 values, not a pooled p95. All-offered denominators include every outcome; here every request completed. Customer target is actual-client-dispatch to first nonempty streamed text. Staff completion is measured from planned arrival and includes client dispatch lag. Nine seconds is a compressed fairness diagnostic, not the application's fifteen-minute promise.

Deadline versus priority improved staff success in every trace: 6 vs 0, 12 vs 0, 7 vs 0, and 5 vs 0. Customer successes fell in every trace: 8 vs 13, 13 vs 14, 16 vs 21, and 14 vs 17. Versus aging, deadline recovered 30 staff completions while customer successes fell from 65 to 51. FIFO achieved 11 staff successes and 29 customer successes. Four traces are too few to establish general statistical significance.

## Architecture and ownership

```mermaid
flowchart LR
 R[Scheduled mixed-prompt runner] --> G[Gateway: selected policy and 128 waiting spaces]
 G --> D[Dispatcher: at most two outstanding requests]
 D --> V[vLLM HTTP server on Pod loopback]
 V --> Q[Qwen model on one L4 GPU]
 Q --> V
 V --> S[Streamed text and token usage]
 S --> G
 G --> R
```

The runner, gateway, dispatcher and vLLM run in one Runpod container. The dispatcher is gateway code, not another deployed service. Each of four gateways exists during the experiment, but only one receives workload at a time. The gateway chooses waiting-request order; vLLM owns inference execution, internal scheduling, batching and KV-cache management. Two outstanding requests is a gateway limit, not a count of GPU kernels or vLLM's configured maximum sequences.

The four policies are FIFO, class priority, priority with aging, and aging with an urgent staff deadline window. They never preempt a running generation. Deadline escalation ranks an unexpired staff deadline within 0.6 s ahead of customers; after a deadline is missed, ordinary aging order applies. This policy does not predict whether the remaining generation can finish in time.

## Fixed protocol

- One NVIDIA L4, driver 595.112.07, 23,034 MiB; Python 3.12.3; vLLM 0.32.0, torch 2.13.0+cu130, transformers 5.19.0.
- Qwen/Qwen2.5-0.5B-Instruct revision `7ae557604adf67be50417f59c2c2f167def9a775`; pinned container digest and settings match the original POC.
- Two outstanding downstream requests, queue 128, queue timeout 120 s; no retries, eviction or preemption. This isolates dispatch order rather than admission rejection.
- Four matched traces with nominal 60% customers; actual per-policy totals: 231 customer, 76 staff, 77 routine requests. Policy order rotates across four positions.
- First 96 arrivals of each normal-phase trace, compressed by 0.01 to 20 requests/s. Staff budget 3 s, aging interval 4.5 s, urgent window 0.6 s. Real inference time is not compressed. This is overload relative to the two-slot gateway; it does not demonstrate full GPU saturation.
- Output caps 32 and 128 tokens, temperature zero. Actual completion totals differ slightly between policy runs, despite matched requests and deterministic sampling settings. Recorded usage and finish reasons preserve this limitation; caps are not exact generated lengths.
- Warmup covers all 36 prompt combinations. Cache state is not reset between trials. Rotated order reduces but cannot remove cache/history effects. No live pharmacy retrieval, patient data, medical-quality evaluation or production workload is involved.

## Reproduce and inspect

See [the predeclared protocol](GPU-POLICY-PROTOCOL.md). Run on a private GPU host with the pinned vLLM model already serving:

```sh
python3 -m admission_lab.gpu_policies --requests 96 --repeats 4 --arrival-scale 0.01 --out results-local/new-pet-gpu-run
```

Use a new output directory. The command does not stop cloud billing. Raw results are in `results/real-gpu-pet-2026-11-24/`: config/source hashes, runtime, model identity, warmup, per-request trial files, gateway journals, engine metrics before/after each trial, summaries, completion marker and file checksum manifest. `--fixture` is only protocol verification and explicitly labels results as fixture execution. All 32 local tests passed.

## Next design decision

A deadline window alone cannot recover most staff work under this overload: 46/76 still missed their deadline. The next useful comparison is a small reserved staff capacity or weighted fairness policy against this deadline baseline, holding the same trace and runtime fixed. Specify the customer responsiveness loss you will tolerate before optimizing that policy. Estimated job cost or slack-aware admission is another possible extension, but requires a credible prediction signal and error analysis.

This experiment supports a resume claim about implementing and measuring application-aware LLM scheduling on real vLLM. It does not support a claim that a production SLA was met, that GPU efficiency improved, or that the policy is novel.

## Cloud closeout

Migrated Pod `tu4xu76w6icqlu` used one L4 at $0.697/hour including temporary storage. Both the migrated Pod and original stopped Pod were verified at $0.00/hour after shutdown. The account display fell from $13.17 to approximately $12.98 before shutdown; this is an approximate display-based cost, not a final invoice. Temporary remote files were erased only after local evidence verification.
