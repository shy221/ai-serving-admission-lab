# Staff deadline escalation — implementation and local results

November 24, 2026. **All new policy findings are simulations. HTTP checks use a deterministic protocol fixture. No GPU was launched and no cloud spending was incurred by this milestone.** Earlier real-GPU results validate FIFO serving, not these new policies.

## Approved rule and implementation

Customers normally precede staff and routine work. A waiting staff task can override that order when its explicit deadline is close. Implemented as policy `deadline`, extending the existing aging policy:

- An unexpired staff deadline with 0–60 seconds remaining gets urgent rank -1.
- Among urgent staff, earlier deadlines go first; arrival/sequence break ties.
- All other waiting tasks retain class priority with aging, including routine promotion.
- Missing or already-passed deadlines do not trigger the urgent override.
- Already-running work is not interrupted; no execution-cost estimator or feasibility test is used.
- Queue capacity and downstream concurrency remain separate and unchanged across policies. A full queue can reject an urgent arrival.

The 60-second window is a configurable experimental starting point. Urgency does not guarantee completion before a deadline. Queued work that has missed its business deadline is not automatically dropped; it falls back to normal aging order. Client requests that expire before being sent are counted as expired and never dispatched.

## Comparison

Four policies × three customer proportions × 20 seeds = 240 comparisons, representing 432,000 offered-request observations across policies. The original 180 FIFO/priority/aging summaries reproduce exactly. These repeated baselines are not independent new samples.

Workload and invented service costs are unchanged from `pet-pharmacy-v1`: 1800 requests over one simulated hour, two service slots, 128 waiting spaces, 30-minute overload interval, and identical request sequences per seed/mix. Staff completion budget is 300 seconds; aging interval 450 seconds; customer first-text target 2 seconds. Numeric targets remain provisional. Simulations drain admitted work without queue expiry or retries.

Nominal 60% customer mix, aggregated over 20 seeds:

| Metric | FIFO | Priority | Aging | Deadline escalation |
|---|---:|---:|---:|---:|
| Staff on-time / all staff offered | 65.60% | 50.77% | 19.83% | 71.88% |
| Customer first text within 2 s / all customer offered | 14.08% | 22.37% | 16.81% | 15.18% |
| Customer mean per-seed p95 first-text time | 299.48 s | 33.73 s | 60.58 s | 129.43 s |
| Routine mean per-seed maximum wait | 305.76 s | 1463.05 s | 905.09 s | 911.86 s |
| Routine completed requests waiting >900 s | 0 | 2505 | 1183 | 2194 |

The mean of per-seed p95/max values is not a pooled percentile or global maximum. First-text and deadline success count rejected offers against success. Waiting percentiles/counts describe completed requests; all rejection counts remain in raw summaries. For the deadline policy at this mix: customer 15,696 completed / 6,182 rejected; staff 5,097 / 1,994; routine 5,050 / 1,981.

Staff deadline success under escalation versus aging was 71.35% versus 51.80% at a 25% customer share, and 72.58% versus 18.85% at 85%. The policy changes who receives scarce capacity; it creates no extra capacity.

## Interpretation

The approved override substantially improves staff deadline outcomes in this synthetic experiment. It also worsens customer responsiveness and can push more routine tasks beyond the proposed 15-minute threshold. Consequently, it should not be called universally better or adopted as a default solely from this result.

This exposes a concrete design tradeoff for the next real-model validation: how much customer responsiveness may be exchanged for callback deadlines, and does routine work need a stronger capacity reservation? No fairness bound, clinical benefit, or production performance claim is established.

## Protocol and verification

31 tests passed. New tests cover the escalation boundary, missing/past deadlines, earliest-deadline ordering, actual concurrent gateway selection, non-preemption, invalid windows, expired-before-send behavior, and deadline metadata stripped before model invocation. A 20-request HTTP replay completed without errors against a fixture; its compressed timing/0.1-second urgency window is only a protocol diagnostic. Its traces and journal are labeled under `results/pet-deadline-2026-11-24/http-fixture/`.

Client `deadline_at` uses the client monotonic clock and is converted into `deadline_after_s` at actual send time. Gateway receipt starts a local monotonic budget. No cross-host absolute monotonic timestamp is transmitted. Staff deadline success in HTTP scoring includes client dispatch lag; transport time can still loosen the gateway's relative budget, so end-to-end deadline precision is not guaranteed.

## Reproduce

From `/Users/shenyiyu/Projects/FirstTechnicalThesis`:

```sh
python3 -m unittest discover -s tests -v
python3 -m admission_lab.pet_experiment --seeds 20 --deadline-window 60 \
  --out results-local/pet-deadline
```

Against a running private vLLM backend:

```sh
python3 -m admission_lab.gateway --policy deadline --deadline-window 60 \
  --aging-interval 450 --concurrency 2 --queue-limit 128 \
  --queue-timeout 1800 --port 8080
```

Staff request metadata example (not a command to run without a backend):

```json
{
  "model": "thesis-model",
  "service_class": "staff",
  "deadline_after_s": 300,
  "messages": [{"role": "user", "content": "Summarize supplied fictional callback records."}],
  "max_tokens": 128,
  "stream": true
}
```

Native vLLM never receives `service_class` or `deadline_after_s`; our gateway consumes them. The pet HTTP runner now forwards deadlines automatically. For short replays, choose a clearly labeled diagnostic urgency window; compressing request arrivals does not compress model execution and does not validate the business-time thresholds.
