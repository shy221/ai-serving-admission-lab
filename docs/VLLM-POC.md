# Milestone 02: vLLM integration POC

Implementation and local protocol verification: November 6, 2026.

**Updated status:** real vLLM/model/GPU execution is now verified on a private Runpod L4 Pod, including gateway streaming and matched burst trials. See [measured GPU results](REAL-GPU-RESULTS.md). The laptop has no compatible GPU/Docker setup; acceptance ran the gateway and runner inside the Pod. A private laptop-to-Pod tunnel remains unimplemented. The instructions below describe the launch path; provider session lifecycle is recorded separately.

## Architecture

```mermaid
flowchart LR
    A[Prompt load generator] --> B[Gateway admission]
    B -->|space available| C[Bounded FIFO waiting]
    B -->|full| R[429 rejection]
    C --> D[Dispatch concurrency slots]
    C -->|queue timeout| X[504 expiry]
    D --> E[vLLM API and internal scheduler]
    E --> F[Model execution on GPU]
```

Responses travel back from vLLM through the gateway to the client; they are not new requests. The dispatcher is gateway logic, not a separately deployed service. vLLM owns batching, internal waiting, model execution and KV-cache allocation. The gateway owns acceptance, FIFO dispatch, and its own queue-time budget. Slots remain occupied until a complete response, terminal stream marker, or failure.

Two distinct settings: `--concurrency 2` allows two outstanding backend requests; `--queue-limit 5` allows five additional requests waiting at the gateway. Backend internal waiting can still occur. Queue expiry happens while waiting at the gateway, before dispatch; it is not an inference completion deadline.

## First real-model run

On a Linux NVIDIA GPU host with a compatible driver, Docker and NVIDIA Container Toolkit, from this repo:

```sh
bash deployment/start-vllm.sh
```

This runs in the foreground. Model: Qwen2.5-0.5B-Instruct, pinned to a repository revision. Container: verified vLLM v0.32.0 image, pinned by digest. Selected as a small integration model, not a representative production workload. Image existence and model revision were checked; driver/model/runtime execution compatibility remains unverified until launch. The first launch downloads image and weights and may take several minutes.

In another terminal on the GPU host, verify direct inference:

```sh
python3 -m admission_lab.prompt_load --base http://127.0.0.1:8000 --requests 1 --max-tokens 64 --out results-local/direct.json
```

If the gateway runs on your laptop instead, forward the GPU host port securely:

```sh
ssh -N -L 8000:127.0.0.1:8000 YOUR_GPU_HOST
```

Then run the gateway from the repository root on the laptop:

```sh
python3 -m admission_lab.gateway --backend http://127.0.0.1:8000 --model thesis-model --concurrency 2 --queue-limit 5 --queue-timeout 10
```

In another terminal:

```sh
curl http://127.0.0.1:8080/ready
python3 -m admission_lab.prompt_load --requests 1 --out results-local/through-gateway.json
python3 -m admission_lab.prompt_load --requests 40 --rate 8 --max-tokens 128 --out results-local/burst.json
curl http://127.0.0.1:8080/metrics
```

The workload alternates short and longer prompts. It does not know actual output length in advance. A small model may handle this load without queueing; first measure its capacity, then choose an overload rate. No claim of a burst-induced rejection is valid without observing it.

To stop: interrupt the client/gateway; on the GPU host run `docker stop thesis-vllm` from another terminal. **Stopping a container does not stop cloud host billing.** Stop/terminate the cloud instance separately, check retained-volume charges and the provider's billing page. Prior project cloud ceiling remains $50.

## Measurement contract

- Client records request outcomes, actual dispatch-to-response latency, first nonempty text-content time (TTFT approximation), gateway queue time header, and dispatch lag. TTFT excludes role-only chunks. It is not an exact engine token timestamp.
- Completion requires the SSE `[DONE]` marker; an interrupted stream is an error. Rejections/expiry count against success over all offered requests. JSON responses are also supported by the gateway.
- Gateway `/metrics` is a JSON diagnostic snapshot, not Prometheus format. It reports active/waiting counts and terminal outcome counters. Per-request timing goes to `results-local/gateway-events.jsonl`, without prompt content, generated text, or credentials.
- vLLM engine metrics remain on backend `/metrics`; collect them separately to identify internal waiting and GPU/cache behavior.
- Prompt-runner result files DO contain generated text; inspect data before publishing. Backend authentication, if needed, uses environment variable `VLLM_API_KEY`; do not put secrets in commands or committed files. Keep the backend private behind loopback/SSH.

## Limits and semantics

The gateway uses Python's threaded standard-library HTTP server for a bounded research experiment, not a hardened production edge. Queue and backend concurrency are bounded, but HTTP handler thread count is not independently capped. Run finite load tests (client maximum 128 requests), not untrusted public traffic.

Upstream timeout bounds individual blocking network operations, not total generation duration. Detecting client disconnect during a queued wait is not implemented; such work can still dispatch. Once a streaming write detects disconnect, the gateway closes its upstream connection and releases its slot, but GPU cancellation/resource reclamation is **not verified**. Backend failures during a stream emit an error event without a successful terminal marker. Do not claim cancellation savings or strict end-to-end deadline enforcement.

No automatic retries or shortest-job estimation are implemented. As of November 24, the gateway supports bounded FIFO, class priority, aging and urgent-staff deadline escalation plus queue expiry; see [deadline results](PET-DEADLINE-RESULTS.md). Real-GPU results recorded November 6 used FIFO only. Engine-level priority scheduling has not been evaluated; gateway urgency does not guarantee completion deadlines.

## Acceptance checklist

Local verification: 14 tests passed. A separate 20-request HTTP smoke run against the explicit protocol fixture completed 11 and rejected 9, with zero errors and zero leaked downstream slots. These counts exercise integration plumbing; they are not model-serving performance results. `bash -n deployment/start-vllm.sh` also passed.

- [x] Actual HTTP request forwarding and streaming, tested with protocol fixture.
- [x] FIFO ordering, concurrency slots, queue capacity, rejection, timed expiry.
- [x] Backend errors and truncated-stream failure release slots.
- [x] Direct/gateway prompt runner and model readiness probe.
- [x] Pinned GPU launch script; model revision and image digest checked remotely.
- [x] Start the real vLLM container on a GPU.
- [x] Record direct and gateway real-model responses.
- [x] Record a real-inference burst experiment and backend metrics. This is not a full capacity characterization.

## Files

`admission_lab/gateway.py`: admission controller and vLLM API proxy.
`admission_lab/prompt_load.py`: scheduled streaming client and result scoring.
`deployment/start-vllm.sh`: GPU-host launch command.
`tests/test_gateway.py`: admission and protocol integration tests.
`tests/fixture_backend.py`: deterministic fake API, explicitly NOT inference.

Sources checked November 6, 2026: [vLLM serving](https://docs.vllm.ai/en/stable/serving/online_serving/), [Docker deployment](https://docs.vllm.ai/en/stable/deployment/docker/), [model card](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct), [vLLM releases](https://github.com/vllm-project/vllm/releases).
