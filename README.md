# AI Serving Admission Lab

**A reproducible study of overload, queue limits, and timely completion.**

How much work should a serving system accept when demand exceeds capacity? This project compares FIFO admission policies using both a discrete-event simulation and a real local HTTP gateway with one synthetic worker. The objective is requests completed within a deadline divided by **all offered requests**—including rejected work in the denominator.

**Status:** research prototype with real vLLM/GPU acceptance verified on one L4. No Kubernetes deployment or production-scale claims. Gateway and experiment runner: Python 3.9+, standard library only; GPU execution uses vLLM.

**November 6 update:** real inference, streaming through the gateway, and three paired overload trials are verified. The five-space queue lowered accepted-request latency but did not improve the all-offered timely completion rate (45.0% versus 46.7%). See [real GPU results](docs/REAL-GPU-RESULTS.md) and the [POC runbook](docs/VLLM-POC.md).

**November 24 update:** the [pet-pharmacy service contract](docs/PET-SERVICE-CONTRACT.md) and FIFO, priority, aging, and deadline dispatch are implemented and evaluated in [simulation](docs/PET-DEADLINE-RESULTS.md) and [16 real-vLLM GPU trials](docs/PET-REAL-GPU-RESULTS.md). All 1,536 real-model requests completed. Priority gave 28.1% customer first-text success within 2 s but 0% staff deadline success; deadline escalation gave 22.1% and 39.5%, respectively. These compressed, fixed-concurrency trials expose a responsiveness/fairness/deadline tradeoff, not production SLA compliance. All 32 local tests pass; the GPU is stopped.

**November 28 update:** [BurstGPT public-trace preparation](docs/BURSTGPT-PREPARATION.md) is complete: a pinned 1.43-million-row source, six audited development/held-out windows, and AIPerf 0.14.0 protocol verification through direct and gateway routes. This milestone is local preparation, not a new GPU performance result.

## Latest result: locate the queue before choosing an admission policy

On December 1, we replayed public BurstGPT development window 2896 at original timing (977 requests, 300 seconds) against Qwen2.5-0.5B-Instruct on one NVIDIA L4 using AIPerf 0.14.0. A FIFO gateway capped at two active **full response streams** created a queue upstream of vLLM, which supported eight concurrent sequences. Raising the cap to eight restored performance close to direct vLLM.

| Route / condition | P95 first text | HTTP 429 | Successful first text within 2 s / all offered |
|---|---:|---:|---:|
| Direct, repeat 0 | 53.583 ms | 0 | 977/977 |
| FIFO cap 2, repeat 0 | 49.797 s | 84 | 110/977 |
| FIFO cap 4, repeat 0 | 751.322 ms | 0 | 977/977 |
| FIFO cap 8, repeat 0 | 56.584 ms | 0 | 977/977 |
| FIFO cap 8, confirmation repeat 1 | 60.790 ms | 0 | 977/977 |

This is a **gateway capacity calibration**, not a new admission-policy result or a production benchmark. Only cap eight was repeated; no held-out GPU evaluation has run. Read the [mechanism, exact window, length breakdown and limitations](docs/BURSTGPT-GPU-RESULTS.md), inspect the [run manifest](results/real-gpu-burst-2026-12-01/manifest.json), or recompute from per-request evidence:

```sh
python3 -m admission_lab.burst_analysis results/real-gpu-burst-2026-12-01
```

```mermaid
flowchart LR
  A[AIPerf: trace-timed arrivals] --> B[FIFO gateway: bounded queue]
  B --> C[Active stream slots: 2, 4 or 8]
  C --> D[vLLM: batching and inference]
  D --> E[Qwen weights on one L4]
  A -. direct comparison .-> D
```

Historical milestones below are retained with their original workloads and measurement boundaries. Their numbers must not be combined with the public-trace result.

## Original simulation finding

Across 100 service-length sequences, with a three-second deadline:

| Waiting spaces | Mean on-time completions / offered |
|---|---:|
| 1 | 72.0% |
| 2 | 72.7% |
| 3 | 70.9% |
| 5 | 62.6% |
| 10 | 49.2% |
| Unlimited | 38.1% |

![Mean timely completion rate](results/simulation.svg)

Two spaces has the highest observed mean among tested limits. Its advantage over one is only 0.74 percentage points; two wins on 55 seeds, ties on 5, and loses on 40. This is **not evidence of a universal optimal queue size**. Admission decisions interact with request lengths and deadlines. Queue length is not the same as remaining work.

## Reproduce

From the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 -m admission_lab.experiment --seeds 100 --out results-local
python3 -m admission_lab.experiment --seeds 100 --http --repeats 3 --scale 0.1 --out results-local
```

The last command runs nine local HTTP experiments, roughly a minute total, and opens loopback ports. Each run schedules 72 requests independently of response completion. One thread per offered request prevents client concurrency limits from silently throttling the arrival schedule. Dispatch lag is recorded. No requests are sent to an external service. `results/` contains the recorded milestone; use `results-local/` for fresh output.

## Try the HTTP gateway

```sh
python3 -m admission_lab.server --limit 5 --queue-timeout 0.5 --port 8080
```

In another terminal:

```sh
curl http://127.0.0.1:8080/health
curl -X POST http://127.0.0.1:8080/work \
  -H 'Content-Type: application/json' -d '{"service_s":0.25}'
```

The endpoint returns 200 on completion, 429 when no waiting space is available, and 504 when a queued request reaches the worker after its queue timeout. `service_s` is a controlled synthetic duration, not a prompt. The gateway starts a single worker; HTTP handlers wait for that worker's result. Queue timeout is checked at dequeue, not by an independent timer, so expiry responses can arrive after the timeout. Expired work is skipped without execution. There is no retry, streaming, running-job cancellation, authentication, or distributed coordination. Disconnecting the client does not cancel its job. Bind is localhost only. This intentionally simple server is not for public exposure.

```mermaid
flowchart LR
  A[Scheduled HTTP arrivals] --> B{Waiting space available?}
  B -->|No| C[429 rejected]
  B -->|Yes| D[FIFO queue]
  D --> E{Expired at dequeue?}
  E -->|Yes| F[504 expired]
  E -->|No| G[One synthetic worker]
  G --> H[200 completed]
```

## Workload and methodology

- Arrivals: 0.8 requests/s during [0,15), 2.4 during [15,30), and 0.8 during [30,60). Exact fractional generation gives 12 + 36 + 24 = 72 requests. Each phase starts with an arrival.
- Service: independently 0.25 s with 75% probability or 2.05 s with 25% probability. Expected demand is 0.7 s/request; ideal serial capacity is about 1.43 requests/s.
- Simulation: seeds 0–99, same trace across policies within each seed, FIFO service, complete draining, no retries or expiry. Three-second deadline includes waiting and service. Equality meets the deadline. Nearest-rank p95 is used in the original labs.
- HTTP: seed 42, limits 2/5/effectively unlimited (72 spaces), three repeats. `--scale 0.1` compresses arrival times, service times, and deadline equally: 60 s becomes 6 s, and the deadline becomes 0.3 s. Client latency includes transport and handling. Results depend on host scheduling, timer precision, and scale; they need not reproduce simulation counts exactly.
- HTTP measurement begins at actual client dispatch. Dispatch lag from the scheduled arrival is recorded separately. Thus the HTTP deadline measures dispatch-to-response, not scheduled-arrival-to-response. Compare lag against the deadline before interpreting results.
- No warmup requests are discarded. HTTP server startup occurs before the workload clock begins. No model cold start is simulated.

See [recorded results and limitations](RESULTS.md). Raw per-request HTTP rows, per-seed simulation rows, and summaries are under `results/`.

## Layout

```text
admission_lab/        reusable simulation, real HTTP gateway, experiment runner
tests/               admission boundaries, expiry, HTTP contract, accounting
results/             recorded reproducible milestone data and figure
lab-01/, lab-02/      preserved original learning experiments
.github/workflows/   test and simulation workflow (runs after pushing)
```

## Why this matters for AI serving

Interactive inference combines variable request lengths with finite compute. Accepting every request can create a queue of answers that arrive too late to be useful. This project isolates admission behavior before introducing inference-runtime complexity. A real model can batch concurrent sequences, has prefill/decode phases and memory constraints, and does not behave like a serial sleep worker. The real GPU milestones measure those differences directly.

Synthetic application-aware policy comparisons and the first public-trace concurrency calibration are complete. Next: validate the fixed cap on held-out traffic, establish downstream overload on development traffic, then evaluate whether an admission policy improves timely success without starving longer requests. Cancellation/resource reclamation remains unverified.

## Development

Tests cover full queues, exact completion boundaries, serial worker ordering, identical workload reuse, request accounting, invalid HTTP input, and expiry without execution. GitHub Actions is configured for Python 3.9 and 3.12; only the local Python version is verified until CI runs. No dependencies need installing.
