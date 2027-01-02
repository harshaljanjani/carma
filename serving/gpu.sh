#!/bin/bash
set -e
cd "$(dirname "$0")"
export VLLM_NO_USAGE_STATS=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1 HF_HUB_DISABLE_TELEMETRY=1
exec uv run --locked vllm serve "${GPU_MODEL:-RedHatAI/Qwen3.5-9B-quantized.w4a16}" \
    --served-model-name carma --host 127.0.0.1 --port 8001 \
    --max-model-len 16384 --gpu-memory-utilization 0.85 \
    --reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder \
    --prefix-match-unit 32 --enable-mamba-shared-prefix-checkpoint \
    --limit-mm-per-prompt '{"image":1}' --enable-prompt-tokens-details "$@"
