#!/usr/bin/env bash
set -euo pipefail
# Run on a Linux NVIDIA GPU host with Docker + NVIDIA Container Toolkit.
# v0.32.0 tag verified Nov 6, 2026; digest pins the actual image contents.
image='vllm/vllm-openai@sha256:befccf0e7e4089aa23926bb6f887a85c0d46c2a99e6de5c5ffdf5cb7957c5b34'
model='Qwen/Qwen2.5-0.5B-Instruct'
revision='7ae557604adf67be50417f59c2c2f167def9a775'
command -v docker >/dev/null || { echo 'Docker is required on the GPU host.' >&2; exit 1; }
command -v nvidia-smi >/dev/null || { echo 'NVIDIA GPU/driver not detected.' >&2; exit 1; }
docker run --rm --name thesis-vllm --gpus all --ipc=host \
  -p 127.0.0.1:8000:8000 \
  -v thesis-hf-cache:/root/.cache/huggingface \
  "$image" \
  --model "$model" --revision "$revision" \
  --served-model-name thesis-model --host 0.0.0.0 --port 8000 \
  --max-model-len 4096 --max-num-seqs 8 --gpu-memory-utilization 0.80
