# Pet-pharmacy scheduling: implemented policies and local results

Later extension: [staff deadline escalation](PET-DEADLINE-RESULTS.md) implements the approved urgent-staff override. The three-policy observations below are preserved as the earlier baseline.

November 24, 2026. **New policy results are simulation-only. HTTP checks use a deterministic protocol fixture, not a model. No cloud resources were started.** Prior real-vLLM measurements remain a separate historical milestone.

## What changed

The gateway now supports FIFO, strict class priority, and priority with aging. Requests may include `service_class` (`customer`, `staff`, `routine`). That metadata influences our gateway, is recorded in its journal, and is stripped before forwarding to vLLM. This is gateway dispatch scheduling; it does not replace or configure the engine's internal scheduler.

The pet-pharmacy workload, objective assumptions and complete policy definitions are in [the service contract](PET-SERVICE-CONTRACT.md). In particular, first-text target 2 seconds and staff deadline 300 seconds are provisional experiment settings. Routine 600/900-second waits reflect the proposed tolerance and its assumed interpretation.

## Scope and result

180 paired simulation comparisons: three policies × three customer proportions × 20 seeds. Each trace offers 1800 requests over one simulated hour, for 324,000 offered-request observations across policies. Every policy uses two service slots, 128 waiting spaces, the same service-cost trace, and no expiry. Aging interval is 450 seconds. Random class mixes and input/output lengths are generated independently. All admitted work drains to completion.

For the nominal 60% customer / 20% staff / 20% routine mix:

| Metric | FIFO | Strict priority | Aging |
|---|---:|---:|---:|
| Customer mean per-seed p95 first-text time | 299.48 s | 33.73 s | 60.58 s |
| Customer first text within 2 s / all customer offers | 14.08% | 22.37% | 16.81% |
| Staff deadline success / all staff offers | 65.60% | 50.77% | 19.83% |
| Routine mean per-seed maximum wait | 305.76 s | 1463.05 s | 905.09 s |
| Routine completed requests waiting >900 s | 0 | 2505 | 1183 |

The means of per-seed percentiles/maxima are not pooled percentiles or global maxima. Success fractions pool counts over all offered requests. Requests rejected by admission count against success.

Across these 20 traces, customer offers = 21,878, staff = 7,091, routine = 7,031. Completed/rejected counts:

| Policy | Customer | Staff | Routine |
|---|---|---|---|
| FIFO | 15,677 / 6,201 | 5,120 / 1,971 | 5,053 / 1,978 |
| Priority | 15,658 / 6,220 | 5,180 / 1,911 | 5,012 / 2,019 |
| Aging | 15,639 / 6,239 | 5,154 / 1,937 | 5,021 / 2,010 |

## What the experiment teaches

Strict priority helps customer responsiveness while substantially delaying routine work. Aging reduces that routine delay, but gives up some customer responsiveness and can further hurt staff deadlines. A five-minute staff completion objective and a 7.5-minute aging promotion are mismatched: aging cannot be assumed to protect that deadline.

Promotion after fifteen minutes does not guarantee dispatch by fifteen minutes. The current running work must finish before the promoted job can start; some routine requests exceed the threshold. Priorities also do not create extra capacity. None of these policies satisfies every proposed target under the chosen overload.

At a 25% customer share, mean routine maximum wait is 837.04 seconds under priority and 475.49 under aging. At 85%, those values become 2027.97 and 904.96 seconds. The benefit/cost balance depends on the mix, not just the policy name. Full seed/mix summaries are under `results/pet-policy-2026-11-24/`.

These are consequences of an intentionally simple model and invented service costs. They are not claims about pet-pharmacy production traffic or vLLM performance. Model quality, continuous batching, output-length estimation error, retrieval latency, preemption, and live medical knowledge are outside this experiment.

## Code and reproduction

Repository root: `/Users/shenyiyu/Projects/FirstTechnicalThesis`.

- `admission_lab/policies.py`: shared deterministic ordering and aging rule.
- `admission_lab/gateway.py`: real HTTP queue admission/dispatch, selected through CLI.
- `admission_lab/pet_workload.py`: fictional records, prompt templates, request classes, independent length dimensions, seeded trace generator.
- `admission_lab/pet_experiment.py`: simulation sweep, per-class scoring, optional HTTP replay.
- `admission_lab/prompt_load.py`: forwards class metadata to our gateway.
- `tests/test_pet_policies.py`: ordering, aging, non-preemption, trace and protocol tests.

```sh
python3 -m unittest discover -s tests -v
python3 -m admission_lab.pet_experiment --seeds 20 --out results-local/pet-policies
```

Against an already-running private vLLM backend, start one gateway at a time, varying only `--policy` initially:

```sh
python3 -m admission_lab.gateway --policy priority --concurrency 2 \
  --queue-limit 128 --queue-timeout 1800 --port 8080
```

For the business-time aging setting, add `--policy aging --aging-interval 450` instead. A queue timeout of ten seconds would expire jobs long before a 450-second aging promotion; configure these together deliberately.

Finite real-time replay (actual inference is not scaled):

```sh
python3 -m admission_lab.pet_experiment --http-only \
  --http-base http://127.0.0.1:8080 --http-requests 96 \
  --arrival-scale 0.025 --out results-local/pet-http-priority
```

This prefix covers the trace's initial normal-arrival phase, compressed into a short run; it is not the full one-hour workload. Compression can itself produce overload. Long-duration aging requires a long run or an explicitly labeled shorter diagnostic aging interval. Keep real-inference observations separate from synthetic timings and simulation targets.

## Validation

23 local tests pass. Three additional HTTP protocol smoke runs offered 40 requests per policy (120 total), with zero transport/stream errors. Each used one downstream slot, eight waiting spaces, and fixture delays; each completed 10 and rejected 30. Aging interval 0.1 seconds was a protocol diagnostic, not the 450-second contract setting. Do not interpret their wall-clock ranking as model performance. Raw fixture traces are labeled explicitly.

The next GPU run should test one selected application contract and calibrated targets. It should not be used to retrofit the simulation into a success claim.
