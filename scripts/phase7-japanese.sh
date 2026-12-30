#!/usr/bin/env bash
# フェーズ7: 日本語の評価 (JamC-QA / M-IFEval-Ja / lang-ja) を、同じ問題・同じ上限でモデルごとに流す。
# 4090 (GPU0) だけを使う。GPU テナント (gpu-tenant.sh) は止めないので、GPU0 と RAM を先に空けておくこと。
# usage: phase7-japanese.sh <qwen38|glm53> [llm-bench quality の追加引数...]
set -euo pipefail
case "${1:-}" in -h|--help|"") sed -n '2,4p' "$0"; exit 0 ;; esac

source "$(dirname "$0")/lib.sh"
TARGET="$1"; shift
BATCH_LOG="${LOGS}/phase7-${TARGET}-$(date +%Y%m%d-%H%M%S).log"
SETS=(data/quality/jamc-qa-40.jsonl data/quality/m-ifeval-ja-26.jsonl data/quality/lang-ja-12.jsonl)
trap stop_all_servers EXIT

case "$TARGET" in
  qwen38)
    export STRATA_MODEL=IQ3_S STRATA_VARIANT=upstream
    "${SCRIPTS}/strata.sh" up GPU=0
    URL=http://127.0.0.1:18080 CONTAINER=llmb-strata NOTE="Strata v0.1.45 Qwen3.8-Flash-Next IQ3_S GPU=0" ;;
  glm53)
    export MAYA_RUN=run-maya-maya-s24.sh MAYA_DOCKER_ENV="${MAYA_DOCKER_ENV:-MAYA_GLM_RAM_HEADROOM_GB=14}"
    "${SCRIPTS}/maya.sh" up --gpu 0
    URL=http://127.0.0.1:18083 CONTAINER=llmb-maya NOTE="Project Maya GLM-5.3-Flash Maya-S24 --gpu 0" ;;
  *) echo "unknown target: $TARGET" >&2; exit 2 ;;
esac

cd "$REPO"
uv run llm-bench wait --base-url "$URL" --timeout 1200 --container "$CONTAINER" --log "${LOGS}/wait-phase7-${TARGET}.log"
log "quality: ${TARGET}"
uv run llm-bench quality --label "q7-ja-${TARGET}" --base-url "$URL" --sets "${SETS[@]}" --max-tokens 6144 --note "$NOTE" "$@"
