# Recorded milestone results

**Newer milestone:** [real vLLM / L4 results](docs/REAL-GPU-RESULTS.md), recorded November 6, 2026. The historical simulation and synthetic-worker results below remain unchanged and should not be confused with inference measurements.

Recorded October 19, 2026 on local macOS / Python 3.9.6. No cloud compute used. Full host/runtime metadata is in `results/metadata.json`.

## Simulation: 100 paired workloads

Seeds 0–99 vary the short/long service sequence. Each limit receives identical work within each seed; all 72 offered requests count in the denominator. Three-second end-to-end deadline; no retry or expiry. The offered traffic schedule and service distribution remain fixed across seeds.

| Waiting limit | Mean timely fraction | Across-seed standard deviation |
|---|---:|---:|
| 1 | 71.96% | 7.04 percentage points |
| 2 | 72.69% | 8.28 percentage points |
| 3 | 70.89% | 9.84 percentage points |
| 5 | 62.57% | 11.56 percentage points |
| 10 | 49.18% | 11.94 percentage points |
| None | 38.08% | 16.34 percentage points |

Across-seed spread is not a confidence interval. Limit two beats one on 55 seeds, ties on 5, and loses on 40. Mean paired advantage is 0.74 percentage points. We do not claim a robust universal optimum. The original seed-42 comparison was exploratory; the wider sweep includes that seed and is not a strictly held-out validation set.

## Real local HTTP transport, synthetic execution

Command: `python3 -m admission_lab.experiment --seeds 100 --http --repeats 3 --scale 0.1`.

One worker sleeps for the synthetic service duration; these are actual HTTP requests and measured wall-clock latencies, not inference. Seed 42, 72 arrivals per run, with all times compressed by 0.1. A timely response completes within 0.3 wall-clock seconds of actual dispatch. There are no retries, queue expiry, or client cancellations in these runs.

| Waiting limit | Timely counts in three runs (out of 72) | Mean timely fraction |
|---|---|---:|
| 2 | 48, 50, 47 | 67.13% |
| 5 | 28, 33, 28 | 41.20% |
| None | 13, 13, 13 | 18.06% |

All 648 HTTP attempts have recorded outcomes, with zero transport errors. Maximum observed client dispatch lag: 5.83 milliseconds against a 300 ms deadline.

The HTTP experiment preserves the directional benefit of bounded admission in this workload. Exact counts differ from simulation: OS timing, HTTP handling, thread scheduling, and timer overshoot alter completion/admission boundaries. Policies run in fixed order (2, 5, unlimited), not randomized; three repeats are a smoke-level local validation, not a hardware performance study. Compression makes overhead proportionally larger. Do not extrapolate these rates to a GPU or a production service.

## Verification and remaining milestone

Six local unit/integration tests pass, including loopback HTTP. Simulation invariants are checked for the full sweep. CI is configured but has not run on GitHub. No inference runtime or GPU has been validated. The original labs remain intact.

Next milestone: replace the synthetic worker with a fixed-capacity model backend and measure time to first token, token generation, per-class latency, memory, and overload/cancellation behavior. A queue limit measured in requests need not track inference resource demand, especially with batching.
