#!/usr/bin/env bash
# Web-service entrypoint: bind the port immediately, initialize behind it.
#
# This script used to run `python scripts/ensure_index.py` — a full embed of the
# corpus — BEFORE exec'ing uvicorn. Nothing listened on the port until that
# finished, so Hugging Face's health check saw a dead port and eventually killed
# the deployment with "Launch timed out, workload was not healthy after 30 min".
#
# Now the app's lifespan hook (src/ritaj/api.py) starts initialization on a
# background thread after uvicorn is already accepting connections:
#   /live   answers immediately  -> the platform knows the process is healthy
#   /ready  503s until warm      -> traffic is withheld, the container survives
#   chat    503 INITIALIZING     -> clients retry instead of seeing a dead socket
set -euo pipefail

# HF Spaces routes to 7860 by default; Railway/others inject $PORT.
PORT="${PORT:-7860}"

# The container app dir is read-only for the runtime user on HF Spaces, so the
# runtime writers (chat log for /admin, calibration overrides) and the embedded
# Qdrant storage default to /tmp there. Local dev (uvicorn directly, no
# start.sh) keeps the repo-root files.
export CHAT_LOG_PATH="${CHAT_LOG_PATH:-/tmp/chat_log.jsonl}"
export CALIBRATION_PATH="${CALIBRATION_PATH:-/tmp/calibration.json}"
# QDRANT_PATH only means anything in embedded mode. In remote mode it must be
# EMPTY, because config.qdrant_problems refuses a configuration carrying both —
# an ambiguous store is how a deployment ends up silently reading an empty local
# directory while everyone believes it is on the cluster.
#
# Unsetting has to happen here rather than on the host: the Dockerfile bakes
# QDRANT_PATH=/tmp/qdrant into the image as the embedded default, and an image
# ENV cannot be removed by clearing a platform variable — it is already in the
# process environment before anything on the host is applied.
if [ "${QDRANT_MODE:-auto}" = "remote" ]; then
  unset QDRANT_PATH
else
  export QDRANT_PATH="${QDRANT_PATH:-/tmp/qdrant}"
fi

# Bind the web port immediately. The background readiness probe checks remote
# Qdrant; a hosting platform must not wait on a cloud /readyz endpoint that can
# hang or require authentication before it sees /live.

# Answer model runs in this container and listens only on loopback. The model
# was baked during the image build; startup must not download anything.
ollama serve >/tmp/ollama-runtime.log 2>&1 &
for _ in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Local Ollama failed to start" >&2
  exit 1
fi

# One worker. Each worker loads its own copy of the embedder (~2 GB) and the
# reranker; two workers on a 2 vCPU / 16 GB Space means two model copies
# competing for two cores, which is slower than one and can OOM.
exec uvicorn ritaj.api:app \
  --host 0.0.0.0 \
  --port "${PORT}" \
  --workers 1 \
  --timeout-keep-alive 65 \
  --log-level info
