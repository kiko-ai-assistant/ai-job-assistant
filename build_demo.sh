#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

no_benchmark=false
for arg in "$@"; do
    case "$arg" in
        no_benchmark|--no-benchmark|--no_benchmark)
            no_benchmark=true
            ;;
        *)
            printf 'Usage: %s [--no-benchmark]\n' "$0" >&2
            exit 2
            ;;
    esac
done

integ() {
    docker compose -f compose.integration.yaml "$@"
}

integ --profile runners stop scheduler runner-telegram

integ --profile runners build runner-telegram

integ --profile runners run \
    --rm \
    --no-deps \
    --entrypoint /opt/parser-venv/bin/python \
    --workdir /opt/parser \
    runner-telegram -m src --login

services="$(integ --profile runners config --services)"
integ --profile runners build

runner_hosts="$(integ run --rm --no-deps -T scheduler --list-runner-hosts)"
selected_runners=()
while IFS= read -r service; do
    if [[ "$service" != runner-* ]] || ! grep -Fxq -- "$service" <<< "$services"; then
        printf 'Scheduler job points to an unknown integration runner: %s\n' "$service" >&2
        exit 1
    fi
    selected_runners+=("$service")
done <<< "$runner_hosts"

running_services="$(integ --profile runners ps --status running --services)"
services_to_stop=()
while IFS= read -r service; do
    case "$service" in
        scheduler)
            services_to_stop+=("$service")
            ;;
        runner-*)
            if ! grep -Fxq -- "$service" <<< "$runner_hosts"; then
                services_to_stop+=("$service")
            fi
            ;;
    esac
done <<< "$running_services"
if [[ -n "${services_to_stop[0]:-}" ]]; then
    integ --profile runners stop "${services_to_stop[@]}"
fi

if [[ "$no_benchmark" == true ]]; then
    integ up -d --wait web "${selected_runners[@]}"
    integ up -d --wait --no-deps --force-recreate scheduler
    exit 0
fi

integ --profile runners create --force-recreate db backend web scheduler "${selected_runners[@]}"
signals=$(mktemp -d)
uv run --project benchmark benchmark/monitor.py \
    --config "${KIKO_BENCHMARK_CONFIG:-benchmark/benchmark.yaml}" --signal-dir "$signals" &
observer=$!
cleanup_benchmark() {
    if [[ -n "$observer" ]]; then
        kill "$observer" 2>/dev/null || true
        wait "$observer" 2>/dev/null || true
    fi
    rm -rf "$signals"
}
trap cleanup_benchmark EXIT

wait_for_benchmark() {
    until [[ -f "$signals/$1" ]]; do
        if ! kill -0 "$observer" 2>/dev/null; then
            wait "$observer" || return $?
            return 1
        fi
        sleep 0.1
    done
}

wait_for_benchmark checked
integ --profile runners start db backend web "${selected_runners[@]}"
wait_for_benchmark idle_complete
integ start scheduler
wait "$observer"
observer=""
