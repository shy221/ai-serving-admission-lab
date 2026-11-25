# Pet-pharmacy service contract v1

Implementation milestone: November 24, 2026. This is an experimental service contract, not a deployed pharmacy service or a validated SLA.

Approved design extension: a staff task with an explicit approaching deadline may outrank customer work. The initial escalation window is a configurable 60 seconds, chosen for experimentation rather than accepted as an optimal business threshold.

## Application meaning

A shared model serves fictional pet-pharmacy customers and staff. Database rules determine stock counts, prescription status, and follow-up facts; the model summarizes supplied records. No live web retrieval, real patient data, prescribing, substitutions, or dosage recommendations are part of this workload. Holding reference data fixed keeps retrieval latency outside the scheduling experiment.

| Class / `service_class` | Application origin | Initial ordering |
|---|---|---:|
| `customer` | A customer is waiting for inventory/order-status assistance | 0 (highest) |
| `staff` | Staff prepare unresolved-order or prescriber-callback handoffs | 1 |
| `routine` | Routine stock-exception and shift-summary jobs | 2 |

Class is assigned by the application/test harness, not inferred from text and not selected by the model. The research gateway trusts the caller because it is loopback-only. Before public use, authenticated application routes must control class assignment; arbitrary callers cannot be allowed to grant themselves priority.

Class, input length, and requested output length are independent dimensions. Every class receives short and longer inputs, and short and longer requested outputs. `staff` is treated as deadline-sensitive deferred work in v0; a separate interactive-staff subclass/flag is not implemented. Customer requests remain high priority when long; cost-based ordering is a separate potential policy.

## Objectives

- Customer: first useful text, ongoing responsiveness, completed-request latency, and outcomes over all offered requests.
- Staff: completion by an explicit workflow deadline, alongside waiting, rejection, and completion counts.
- Routine: steady progress; target waiting below 600 seconds and escalate priority before/around 900 seconds. These interpret the proposed 10–15 minutes as gateway waiting, not total task duration.

Two numeric values are **provisional experiment settings**, not user/business commitments: first-text target 2 seconds, and staff completion deadline arrival + 300 seconds. They must be calibrated before claiming a real service objective. The user's routine-work tolerance motivates the 600/900-second thresholds. No hard waiting guarantee is claimed.

## Compared policies

All policies share queue capacity, downstream concurrency, and non-preemptive gateway dispatch. Already-running requests are not interrupted. A full queue rejects the new arrival; priority does not evict a previously admitted request. No automatic retry.

1. `fifo`: oldest waiting arrival first, ignoring class.
2. `priority`: customer, then staff, then routine; FIFO within a class.
3. `aging`: effective priority = max(0, base priority - floor(wait / aging interval)); FIFO breaks ties. Default interval 450 seconds. Staff reach highest priority after 450 seconds; routine after 900 seconds, and can advance one level after 450 seconds. Promotion affects ordering, not a reserved execution slot or a completion guarantee.
4. `deadline`: retain aging, but promote waiting staff tasks to an urgent lane above customer work when 0 <= deadline - now <= 60 seconds. Urgent tasks use earliest deadline first, then arrival order. Other tasks retain aging order. Tasks with missing or already-passed deadlines do not receive the urgent override. This is a hybrid escalation rule, not global EDF or a service-time feasibility estimator.

The 300-second staff deadline is measured but not used for ordering in FIFO/priority/aging. The new deadline policy uses it for escalation. No gateway policy interrupts running requests or automatically discards already-missed staff work solely because its business deadline passed. The client can avoid sending work whose deadline has already passed before dispatch; queue timeout remains a separate mechanism. A full queue can still reject urgent staff requests.

HTTP metadata: only staff may supply finite `deadline_after_s` in (0, 3600], interpreted as a remaining budget from gateway receipt. The gateway converts it to its monotonic clock and strips the metadata before forwarding to vLLM. Network transit can shift this server-relative budget versus the caller's original deadline; the client independently scores against the original planned deadline including dispatch lag. Production clock/transport semantics need further design.

## Workload provenance

`admission_lab/pet_workload.py` defines fictional product/order records and nine task templates (three per class). Long context repeats the supplied records; it is a controlled construction, not a diverse real document corpus. There is no external benchmark dataset. Unknown facts should remain unknown in generated answers.

Version `pet-pharmacy-v1`: one simulated hour, arrivals 0.2/s for [0,600), 0.8/s for [600,2400), and 0.2/s for [2400,3600). There are exactly 1800 offered requests. Customer shares 25%, 60%, and 85% are nominal sampling probabilities; remaining probability is split evenly between staff/routine. Each input/output length choice independently has 50% probability, not an exact quota. Seeds 0–19 make each policy see identical offered work within a seed/mix. Source hashes and trace fingerprints are saved.

Synthetic prefill times are 0.5/2.0 seconds for short/long input; decode times are 1.5/5.0 seconds for short/long requested output. These are invented costs to expose tradeoffs, not measured Qwen/vLLM timings. Simulation first-text time = wait + synthetic prefill. Simulation capacity is two serial service slots, which does not model continuous batching.

## Measurements and interpretation

Record per-class offered/completed/rejected/expired/error counts; first-text target success over all offered requests; completed-request p95 first-text/wait; staff deadline success over all staff offers; routine waits exceeding 600/900 seconds. Rejected requests have no waiting percentile and must be reported separately. Simulations drain all admitted work, without queue expiry, to isolate ordering.

The HTTP runner measures first nonempty text-content arrival, not an engine token timestamp. Its finite replay compresses arrival spacing and staff deadlines but **does not compress real inference time**. Configure gateway aging/expiry separately in actual seconds. Such a short replay does not validate ten-minute or fifteen-minute objectives.

## Definition of done for this milestone

- [x] Explicit class metadata and FIFO/priority/aging implementations in the real gateway.
- [x] Varied synthetic prompts with class/length separation and deterministic traces.
- [x] Tests for ordering, aging, non-preemption, capacity/accounting, and metadata separation.
- [x] Original 180 comparisons plus an extended 240-comparison sweep (including reproduced baselines), and protocol-fixture HTTP verification. See [deadline results](PET-DEADLINE-RESULTS.md).
- [ ] Run these new policies against real vLLM/GPU inference. Earlier November 6 GPU results cover FIFO queue limits only.
- [ ] Validate/calibrate business targets, larger prompt diversity, and output usefulness.
