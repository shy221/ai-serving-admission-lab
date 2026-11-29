# BurstGPT preparation and replay boundary

November 28, 2026. Local preparation complete; **no new GPU experiment has run**. AIPerf 0.14.0 sent eight real-trace-derived synthetic prompts directly to a protocol fixture and the identical eight through the FIFO gateway. All sixteen responses parsed successfully; payload sets matched, input text lengths matched the targets, requested output caps and `ignore_eos` survived forwarding, and the gateway drained. All 35 project tests pass. Fixture timings and fake usage are not inference measurements.

## What replay owns

Replay is the demand producer and measurement client. It reads a selected trace, constructs synthetic prompts, schedules arrivals independently of response completion, sends HTTP requests, drains outstanding requests, and records outcomes and client-side timing. It must expose transformations, exclusions and delays caused by the load generator.

The gateway decides admission and waiting order. vLLM decides inference execution, internal batching and KV-cache allocation. Replay does not reproduce the original GPT models, original text, users' business priorities, their retry behavior, or response quality. It does not demonstrate live-user adoption. A fixed schedule specifies intended arrival times; it is not evidence that the client actually met them.

## Public source and attribution

Source: Yuxin Wang et al., **BurstGPT: A Real-world Workload Dataset to Optimize LLM Serving Systems**, arXiv:2401.17644, [authors' repository](https://github.com/HPMLL/BurstGPT). Pinned commit `d895a53bb7b8ec137d0d2fe203b335835a78c10a`, file `data/BurstGPT_1.csv`, SHA-256 `46fc9480ef0b748ecb2b51d512ff08c196b031782cbe6f78e28044d768e86d5a`. Source license CC BY 4.0; the license and citation accompany the modified subsets.

The downloaded file has 1,429,737 rows, including 25,443 zero-output records. Its timestamps span 5–5,269,973 seconds; they do not establish an absolute calendar date. Median input/output counts are 251/34; p99 counts are 3,387/1,491. These whole-file statistics include zero-output records. The downloaded file has the original six-column schema, without session IDs or original prompt text.

Reference: [NVIDIA AIPerf BurstGPT tutorial](https://docs.nvidia.com/aiperf/dev/tutorials/datasets-inputs/profile-with-burst-gpt-traces). The installed and verified version is 0.14.0, rather than an unpinned dev installation.

## Cohort and windows

For the initial single-model replay, use the ChatGPT / API-log cohort (1,106,998 rows before exclusions). Mixing original GPT-4 and ChatGPT records into one Qwen service would obscure an additional model difference; this cohort keeps that source label fixed. It remains a Qwen surrogate for a recorded traffic pattern.

Five-minute windows are aligned to multiples of 300 source seconds. The first 70% of complete time bins are development; the last 30% are held out. Split: 3,688,800 seconds. A partial final bin is excluded from selection. Within each partition, select the 25th, 50th and 95th percentiles of eligible request count among nonempty complete bins, with deterministic tie-breaking. Window selection used traffic characteristics only, not serving outcomes. No held-out serving outcome has been produced or used to choose a policy.

Replay eligibility: positive input and output counts, output <=1,024 tokens (gateway contract), and input+output <=4,000 tokens (provisional 4,096-context envelope with wrapper headroom). Rows are excluded rather than clipped, and every excluded cohort row in a selected window remains in its audit sidecar. These exclusions bias the study away from the longest requests; this is not a full-trace benchmark or evidence of long-request fairness. Recorded output length is being used to construct an offline workload subset, not as an online prediction signal.

Only timestamps are rebased to the window boundary. Interarrival spacing and leading idle time are preserved in the six main CSVs. No request-rate rescaling is applied to those CSVs. The local smoke prefix alone compresses gaps by 1,000 for protocol verification.

| Partition | Label | Cohort rows | Replay eligible | Peak eligible arrivals in 1 s | Recorded output tokens, eligible |
|---|---|---:|---:|---:|---:|
| development | quiet | 43 | 41 | 1 | 14820 |
| development | typical | 130 | 126 | 2 | 21655 |
| development | busy | 977 | 977 | 8 | 141101 |
| heldout | quiet | 21 | 21 | 1 | 2801 |
| heldout | typical | 189 | 180 | 2 | 556 |
| heldout | busy | 674 | 674 | 3 | 4721 |

![Traffic characteristics](../results/burstgpt-preparation-2026-11-28/window-characteristics.png)

“Busy” here means high five-minute request count. It does not establish a harmful burst or GPU saturation. The held-out busy window has many fewer output tokens than the development busy window. Input and output demand must be examined separately; neither request count nor their unweighted token sum is a calibrated GPU service-time estimate.

## Token and output controls verified locally

The pinned Qwen tokenizer revision is `7ae557604adf67be50417f59c2c2f167def9a775`. AIPerf synthesizes text with the requested **bare-text** token count. In the eight-request check, Qwen's templated input was 29 tokens longer. `--apply-chat-template` affects AIPerf's accounting; it did not make the bare trace length include that overhead. The check explicitly retokenizes payloads and verifies context fit. Before a paid run, preflight every generated prompt and compare actual vLLM usage with target counts. Do not infer full-window token fidelity from an eight-row smoke test.

AIPerf maps recorded output length to `max_tokens`. A cap alone does not force that length. Controlled length replay also requests the vLLM-specific `ignore_eos:true`; the gateway now validates and forwards that boolean. Direct and gateway routes also use temperature zero. The fixture proves the control reaches the backend, not that real vLLM generates the required length. That must pass a real-model acceptance check before performance comparisons.

These forced-length prompts are load shapes, not meaningful answers. The trace does not supply the original tokenizer or content. No business class or deadline is inferred. The first public-trace baseline uses FIFO only. A future length estimator must not use replay-provided `max_tokens` as if it were an independent user prediction: in this benchmark it encodes the recorded answer length and would leak the oracle.

## Reproduce local preparation

The inspector uses Python 3.9+ with no extra dependencies:

```sh
python3 -m admission_lab.burst_trace --download \
  --source results-local/burstgpt-source/BurstGPT_1.csv \
  --out results-local/new-burstgpt-inspection
```

This pins the download and verifies its hash. Use a new empty output directory. Full downloaded data stays under ignored `results-local/`, not in the Git archive. Committed evidence includes six CSV subsets, row-level audits, all complete window counts, provenance, license/citation, local fixture evidence and checksums.

For optional AIPerf verification, use a separate Python 3.12 environment and install `aiperf==0.14.0`. Resolved versions from this Mac are in `configs/aiperf-0.14.0-local.lock.txt`; the GPU host must record its own environment. Download only the pinned tokenizer files, not model weights, then run:

```sh
.venv-aiperf/bin/python tests/run_aiperf_smoke.py \
  --source results/burstgpt-preparation-2026-11-28/development-typical.csv \
  --tokenizer /absolute/path/to/pinned/Qwen/tokenizer \
  --out results-local/new-aiperf-smoke
```

The script directs dataset caches into `results-local/` and sets the tokenizer offline. It retains failure logs and refuses overwriting evidence. No model inference occurs in this command. The sixteen-request fixture experiment is separate from the 35 unit/integration tests.

## Next GPU baseline, before policy design

1. Preflight the complete development inputs with the pinned tokenizer, including chat overhead, byte size and context fit. Test actual generated token counts with and without the gateway, and verify the generator's observed scheduling lag is small relative to interarrival gaps. Source row and client correlation IDs must survive result analysis.
2. Keep the known L4 / Qwen / vLLM configuration fixed. Replay uncompressed development quiet, typical and busy windows against direct vLLM and FIFO gateways with downstream concurrency 2, 4 and 8, with queue 128. Use independent repeated runs and rotate route order. Set an explicit, consistent prefix-cache reset or warmup condition; rotation alone does not remove cache-history effects. Drain between trials and retain failures. Do not limit AIPerf client concurrency to two; that would throttle offered traffic before the gateway.
3. Record all offered outcomes, first text, completion, client scheduling lag, actual prompt/completion counts, gateway wait, and vLLM running/waiting/KV-cache metrics. Distinguish gateway rejections from backend saturation. A two-second first-text threshold is provisional and must be reported alongside latency distributions.
4. Diagnose whether the observed issue is gateway serialization, engine queueing, long-prefill interference, or something else before choosing the intervention. Capacity calibration can justify a separately labelled load-scaled experiment if unmodified trace demand does not expose a failure. Do not quietly compress time to manufacture the result.
5. Freeze the intervention and evaluation criteria before running held-out windows. No estimated-shortest-job implementation or public-trace policy improvement is claimed yet. No new GPU was provisioned during this milestone.
