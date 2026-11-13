#!/usr/bin/env bash
# Local LLM server (Ollama) for development, user space, no root (decision D3).
#   scripts/llm.sh install   create the micromamba env "ollama" (conda-forge CUDA 13 build)
#   scripts/llm.sh start     start the server on 127.0.0.1:11434 (logs: $FLOWOPS_STORE/ollama)
#   scripts/llm.sh pull      pull the dev chat model and the embedding model
#   scripts/llm.sh stop      stop the server
#   scripts/llm.sh status    version + installed models
#
# Why conda-forge and not the official tarball: GitHub release downloads ran at ~10 KB/s on this
# connection (2026-11-13) while conda-forge ran at ~5 MB/s. Models live on D: (OLLAMA_MODELS).
# The server is pinned to cores 8-11 at nice 19 because this machine is shared (see PROGRESS).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"

OLLAMA_VERSION="0.32.15"
CHAT_MODEL="${FLOWOPS_DEV_CHAT_MODEL:-qwen2.5:3b}"
EMBED_MODEL="${FLOWOPS_EMBEDDING_MODEL:-all-minilm}"
LOG_DIR="$FLOWOPS_STORE/ollama"
export OLLAMA_HOST=127.0.0.1:11434

run() { micromamba run -n ollama ollama "$@"; }
up() { curl -s -m 2 "http://$OLLAMA_HOST/api/version" >/dev/null 2>&1; }

case "${1:-status}" in
  install)
    micromamba create -y -n ollama -c conda-forge "ollama=${OLLAMA_VERSION}=cuda_130*" ;;
  start)
    if up; then echo "already running"; exit 0; fi
    mkdir -p "$LOG_DIR" "$OLLAMA_MODELS"
    OLLAMA_KEEP_ALIVE=10m nohup taskset -c 8-11 nice -n 19 \
      micromamba run -n ollama ollama serve >"$LOG_DIR/serve.log" 2>&1 &
    for _ in $(seq 1 30); do up && { echo "started (log: $LOG_DIR/serve.log)"; exit 0; }; sleep 1; done
    echo "server did not come up; see $LOG_DIR/serve.log" >&2; exit 1 ;;
  pull)
    for m in "$EMBED_MODEL" "$CHAT_MODEL"; do
      for try in 1 2 3; do run pull "$m" && break; echo "retry $try for $m" >&2; done
    done ;;
  stop)
    pkill -f "ollama serve" && echo "stopped" || echo "not running" ;;
  status)
    if up; then curl -s "http://$OLLAMA_HOST/api/version"; echo; run list; else echo "not running"; fi ;;
  *) echo "usage: $0 install|start|pull|stop|status" >&2; exit 2 ;;
esac
