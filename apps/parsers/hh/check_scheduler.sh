#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../../.."
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --web ) ]]; then
    echo "Usage: bash apps/parsers/hh/check_scheduler.sh [--web]" >&2
    exit 2
fi
docker info >/dev/null
docker compose version
if [[ -n "${HH_LLM_MODEL:-}" && -z "${HH_LLM_API_KEY:-}" && -t 0 ]]; then
    read -rs -p "HH LLM API key: " HH_LLM_API_KEY
    printf '\n'
    export HH_LLM_API_KEY
fi
if [[ -n "${HH_LLM_API_KEY:-}" && -z "${HH_LLM_MODEL:-}" ]] ||
   [[ -n "${HH_LLM_MODEL:-}" && -z "${HH_LLM_API_KEY:-}" ]]; then
    echo "Set HH_LLM_API_KEY and HH_LLM_MODEL together or leave both unset." >&2
    exit 2
fi
export KIKO_SCHEDULER_CONFIG=./apps/scheduler/config/scheduler.hh.yaml
export DB_PASSWORD="${DB_PASSWORD:-hh-isolated-local-db}"
export PARSER_API_KEY="${PARSER_API_KEY:-$(openssl rand -hex 24)}"

stand() {
    docker compose -p kiko-hh-check -f compose.integration.yaml --profile runners "$@"
}

stand config -q
stand up -d --build --wait db backend runner-hh
if [[ ${1:-} == --web ]]; then
    stand up -d --build --no-deps web
    echo "Vacancies: http://127.0.0.1:${WEB_PORT:-8081}/vacancies"
fi
stand build scheduler
stand run --rm --no-deps -T scheduler --list-runner-hosts
trap 'stand stop scheduler' EXIT
stand up -d --no-deps --force-recreate scheduler
echo "Press Ctrl+C after three run_finished events to stop the scheduler."
stand logs --since 15s -f scheduler runner-hh
