# BurstGPT gateway concurrency calibration

Measured December 1, 2026 (Pacific); run started December 2, 00:54 UTC. Run ID: `real-gpu-burst-2026-12-01`.

## Conclusion and mechanism

A restrictive gateway concurrency cap created a bottleneck upstream of vLLM on this workload. Changing the gateway cap from two to eight active requests restored first-text latency close to the direct-vLLM baseline. This is a capacity calibration finding, not evidence that a new admission algorithm protects an overloaded GPU.

`Admission.acquire()` in `admission_lab/gateway.py` increments an active counter before forwarding. The slot is released in the HTTP handler's `finally` block after the entire response stream ends, not after the first token. With concurrency two, at most two generations can run through the gateway simultaneously; the remaining admitted requests wait FIFO. vLLM was configured with `--max-num-seqs 8`, so this cap prevented it from exploiting more concurrent sequences. Increasing the gateway cap is the only intended serving intervention; queue size, policy, model, GPU, trace timing and runtime settings remained fixed.

The observed limit-two queue reached 128 waiting requests and rejected 84 with HTTP 429. Its p95 gateway wait was 49.731 s versus p95 client first-text time 49.797 s. The engine's sampled running count reached two and its waiting count remained zero. With limit eight, sampled engine running reached seven, gateway waiting stayed zero, and no requests were rejected. These are one-second snapshots and separate percentiles: they support the queue-location diagnosis, not a claim of measured GPU compute utilization or an exact per-request subtraction of percentiles.

The two-request baseline was a deliberately restrictive calibration point. Calling this a roughly 880x improvement without that context would exaggerate the contribution. We did not optimize vLLM kernels, invent batching, or change a scheduling policy.

## Results

All routes use bounded FIFO, queue capacity 128 excluding active requests, a 120 s queue timeout, and no client retries. The direct route bypasses the gateway. All offered requests, including failures, remain in the success denominator. The provisional responsiveness target is first nonempty text within 2 s from actual client dispatch, conditional on eventual request success. This is request-level timely success, not output-token goodput or a completion deadline. Nearest-rank p95 is calculated over successful requests only; failures are separate.

| Repeat | Route | Completed/offered | HTTP 429 | P95 first text (ms) | Successful first text within 2 s / all offered |
|---|---|---:|---:|---:|---:|
| 0 | direct | 977/977 | 0 | 53.583 | 977/977 (100.00%) |
| 0 | gateway-2 | 893/977 | 84 | 49797.094 | 110/977 (11.26%) |
| 0 | gateway-4 | 977/977 | 0 | 751.322 | 977/977 (100.00%) |
| 0 | gateway-8 | 977/977 | 0 | 56.584 | 977/977 (100.00%) |
| 1 | gateway-8 | 977/977 | 0 | 60.790 | 977/977 (100.00%) |

Primary before/after: repeat 0, 49,797.094 ms to 56.584 ms; rejections 84/977 to 0/977; timely success 110/977 (11.26%) to 977/977 (100%). Confirmation condition: repeat 1 of gateway eight, 60.790 ms and 977/977 timely successes. These are two named trials, not a pooled range or confidence interval. The user stopped the remaining repeat work after this confirmation. Only gateway eight was repeated; the interrupted second gateway-four trial is excluded. Five complete trials contain 4,885 offers, 4,801 completions and 84 rejections.

## Exact window and execution identity

- Dataset: HPMLL/BurstGPT `data/BurstGPT_1.csv`, commit `d895a53bb7b8ec137d0d2fe203b335835a78c10a`, full-file SHA256 `46fc9480ef0b748ecb2b51d512ff08c196b031782cbe6f78e28044d768e86d5a`.
- Cohort: ChatGPT API logs. Development busy window **2896**, source seconds **[868800,869100)**, selected at the 95th percentile of eligible counts in nonempty development bins. All 977 cohort rows in this window are eligible; none were excluded within this window. Window file SHA256 `75c8a969a60368a34a682fbb196981f3e9e204e50c65a6857689c04fa05f2522`.
- Scale **1x**: original one-second timestamp granularity/interarrival timing, no compression, 977 arrivals over a 300 s window, average 3.257 requests/s, peak eight in one second. This was not a load-calibrated saturation target for an L4.
- Runtime: one NVIDIA L4, vLLM 0.32.0, Qwen/Qwen2.5-0.5B-Instruct revision `7ae557604adf67be50417f59c2c2f167def9a775`, served as `thesis-model`; max model length 4096, max sequences eight, GPU memory utilization setting 0.80, prefix caching disabled for every route. Image digest and launch command are in the manifest/config.
- Client: AIPerf 0.14.0, independently scheduled arrivals; replay scheduling p99 approximately 5–6 ms, zero reported degraded scheduling in these trials. Acceptance probes precede measurement; model loading is excluded. The engine drains between trials; there is no separate representative-load warmup period discarded from the trace.
- Synthetic prompt text follows recorded input lengths with 29 additional Qwen chat-template tokens. Recorded output lengths become forced output targets through `max_tokens` and `ignore_eos`; successful requests had zero token-length mismatches. This reproduces a load shape, not original GPT behavior, user intent or answer quality. Output lengths must not be treated as advance predictions by a future online scheduler.
- The earlier quoted counts 100 / 1,878 / 300 do not match this committed selection. Their provenance is unresolved; they are not aliases for this run. The authoritative current six-window inventory is `results/burstgpt-preparation-2026-11-28/inspection.json`.

## Request length and fairness boundary

The longest-output group is defined descriptively from the trace: recorded output length at or above its p95, **187 tokens**, 49 of 977 offers. At gateway two, 45/49 completed, four were rejected and 11/49 (22.45%) met the first-text target. At gateway eight, all 49 completed and met the first-text target in both trials. Repeat-zero p95 completion for this group was 1.657 s (direct: 1.649 s). The remaining 928 requests also all completed and met the first-text target at gateway eight.

This is an offline outcome breakdown, not a fairness guarantee or an online length-based decision. The selected window is narrow, and the broader eligibility rule excludes outputs over 1024 and input+output over 4000 tokens. There is no evidence here about truly long-context requests, starvation under sustained overload, tenant fairness or application priorities. The prior synthetic pet-policy experiments remain a separate policy study and must not be merged into this trace result.

## Traceability and reproduction

From repository root, with Python 3.9+ and no dependencies:

```sh
python3 -m admission_lab.burst_analysis results/real-gpu-burst-2026-12-01
python3 -m unittest discover -s tests -v
```

Evidence is under `results/real-gpu-burst-2026-12-01/`: `manifest.json` identifies the source/runtime; `analysis.json` contains recomputed metrics and length groups; `summaries.json` and per-trial `requests.json` contain source-indexed outcomes; `samples.jsonl` and gateway event journals establish queue location; scalar AIPerf exports retain client timing/metadata/errors. Client request UUIDs join gateway events to requests. `executed-source/` preserves the exact runner/gateway code. `SHA256SUMS` covers the original 68-file export; `PUBLICATION-SHA256SUMS` covers this publication, excluding itself.

`stopped-early.json` is the actual completion record. `configs/burst-baseline.json` and the run config preserve the original eight-trial intent, not a claim that eight trials completed. The interrupted trial and bulky per-token arrays/generated text were omitted as specified in `export-policy.json`. The GPU was subsequently stopped and Runpod showed Not running and $0.00/hr.

## What remains unproven

No held-out inference evaluation has run. Repeating the same window checks repeatability, not generalization. No estimated-shortest-job, deadline or priority improvement is claimed on BurstGPT. There is no demonstrated downstream overload at gateway eight on this window. The next admission-policy study must first establish a downstream capacity problem, freeze its intervention and thresholds using development traffic, then evaluate on held-out traffic. The prepared holdout protocol is `configs/burst-holdout-plan.json`; it is not execution evidence.

## Resume wording supported now

Built an instrumented vLLM serving gateway and replayed a 977-request BurstGPT window on one NVIDIA L4 with Qwen2.5-0.5B; diagnosed a full-stream concurrency bottleneck and raised the FIFO gateway cap from 2 to 8, improving 2-second first-text success from 110/977 to 977/977 and reducing HTTP 429 rejections from 84 to zero.

The explicit latency pair is 49.797 s to 56.584 ms in repeat zero; an independent repeat of gateway eight measured 60.790 ms. Do not claim production-scale deployment, a new scheduling algorithm, general optimality of eight or a held-out policy win.
