# Pet-pharmacy service contract v0

Implementation milestone: November 24, 2026. This is an experimental service contract, not a deployed pharmacy service or a validated SLA.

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

The 300-second staff deadline is measured but **not used for ordering** in these three policies. Consequently, staff can miss deadlines before their 450-second age promotion. Earliest-deadline or slack-aware scheduling is not yet implemented.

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
- [x] 180 simulation comparisons and protocol-fixture HTTP verification.
- [ ] Run these new policies against real vLLM/GPU inference. Earlier November 6 GPU results cover FIFO queue limits only.
- [ ] Validate/calibrate business targets, larger prompt diversity, and output usefulness.
