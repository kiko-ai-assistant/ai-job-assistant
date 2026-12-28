"""Host-side observer. Docker containers are owned by the caller."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import math
from pathlib import Path
import sys
import time
from uuid import uuid4

import yaml

from report import write_report


def load_config(path):
    cfg = yaml.safe_load(path.read_text())
    if not isinstance(cfg, dict) or not isinstance(cfg.get("containers"), dict):
        raise ValueError("containers must be a mapping")
    if not isinstance(cfg.get("output"), str) or not cfg["output"].strip():
        raise ValueError("output must be a directory path")
    targets = cfg["containers"]
    names = set()
    for key, item in targets.items():
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name or name in names:
            raise ValueError(f"{key}: missing or duplicate container name")
        names.add(name)
        for flag in ("vacancy_metrics", "delayed"):
            if flag in item and type(item[flag]) is not bool:
                raise ValueError(f"{key}: {flag} must be a boolean")
        if "runs" in item and (type(item["runs"]) is not int or item["runs"] < 1):
            raise ValueError(f"{key}: expected a positive run count")
        if item.get("vacancy_metrics") and not item.get("runs"):
            raise ValueError(f"{key}: vacancy metrics require runs")
    if not any("runs" in item for item in targets.values()):
        raise ValueError("configure at least one parser with runs")
    for field in ("sample_seconds", "idle_seconds", "startup_timeout_seconds", "active_timeout_seconds"):
        value = cfg.get(field)
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{field} must be positive and finite")
    return cfg


def discover(client, targets):
    existing = {c.name: c for c in client.containers.list(all=True)}
    missing = [t["name"] for t in targets.values() if t["name"] not in existing]
    if missing:
        raise ValueError("Missing containers: " + ", ".join(missing))
    return {k: existing[t["name"]] for k, t in targets.items()}


def ready(container):
    container.reload()
    state = container.attrs["State"]
    return state["Running"] and state.get("Health", {}).get("Status", "healthy") == "healthy"


def memory(container):
    stats = container.stats(stream=False, one_shot=True)["memory_stats"]
    counters = stats.get("stats", {})
    cache = counters.get("total_inactive_file", counters.get("inactive_file", 0))
    return max(0, stats["usage"] - cache)


def events(container, since, parser):
    data = container.logs(since=int(since), timestamps=False)
    for line in data.splitlines():
        try:
            item = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if (isinstance(item, dict) and item.get("parser") == parser
                and isinstance(item.get("run_id"), str)
                and item.get("event") in ("run_started", "run_finished", "vacancy_metrics")):
            yield item


def ingest(records, parser, entries, start):
    for e in entries:
        key = parser, e["run_id"]
        if e["event"] == "run_started" and e["timestamp"] >= start:
            records.setdefault(key, {})["run_started"] = e
        elif key in records:
            records[key][e["event"]] = e


def finished(records, targets):
    for parser, target in targets.items():
        if "runs" not in target:
            continue
        runs = [r for (name, _), r in records.items() if name == parser]
        if len(runs) > target["runs"]:
            raise ValueError(f"{parser}: unexpected extra run")
        if len(runs) < target["runs"] or any("run_finished" not in r for r in runs):
            return False
    return True


def signal(directory, name):
    if directory:
        (directory / name).touch(exist_ok=False)
    print(name, flush=True)


def observe(cfg, containers, samples, records, signals):
    targets = cfg["containers"]
    idle = {k: c for k, c in containers.items() if not targets[k].get("delayed")}
    parsers = [k for k in containers if "runs" in targets[k]]
    deadline = time.monotonic() + cfg["startup_timeout_seconds"]
    signal(signals, "checked")
    while not all(ready(c) for c in idle.values()):
        if time.monotonic() >= deadline:
            raise TimeoutError("services did not become ready")
        time.sleep(min(1, cfg["sample_seconds"]))

    with ThreadPoolExecutor(max_workers=len(containers)) as pool:
        def sample(group, phase):
            began = time.time()
            values = dict(zip(group, pool.map(memory, group.values())))
            samples.append((began, time.time(), phase, values))

        until = time.monotonic() + cfg["idle_seconds"]
        while True:
            sample(idle, "idle")
            remaining = until - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, cfg["sample_seconds"]))

        start = time.time()
        signal(signals, "idle_complete")
        deadline = time.monotonic() + cfg["active_timeout_seconds"]
        since = start
        while time.monotonic() < deadline:
            # Include the previous second again; events are idempotent by UUID.
            next_since = time.time() - 1
            results = pool.map(lambda p: list(events(containers[p], since, p)), parsers)
            for parser, entries in zip(parsers, results):
                ingest(records, parser, entries, start)
            since = next_since
            if finished(records, targets):
                sample(containers, "post")
                for (parser, rid), run in records.items():
                    if run["run_finished"]["status"] not in ("succeeded", "partial"):
                        raise ValueError(f"{parser}/{rid}: {run['run_finished']['status']}")
                    if targets[parser].get("vacancy_metrics") and "vacancy_metrics" not in run:
                        raise ValueError(f"{parser}/{rid}: missing vacancy metrics")
                return
            # Delayed services can still be stopped during the launch barrier.
            group = {k: c for k, c in containers.items() if k in idle or ready(c)}
            sample(group, "workload")
            time.sleep(cfg["sample_seconds"])
    raise TimeoutError("missing terminal events before active timeout")


def main():
    import docker
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--config", type=Path, required=True)
    cli.add_argument("--signal-dir", type=Path)
    args = cli.parse_args()
    cfg = load_config(args.config)
    output = Path(cfg["output"]) / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
    output.mkdir(parents=True)
    samples, records = [], {}
    error = None
    try:
        with closing(docker.from_env(timeout=10)) as client:
            containers = discover(client, cfg["containers"])
            observe(cfg, containers, samples, records, args.signal_dir)
    except Exception as exc:
        error = str(exc)
    error = write_report(output, cfg["containers"], samples, records, error)
    if error:
        print(error, file=sys.stderr)
    print(output, flush=True)
    return int(error is not None)


if __name__ == "__main__":
    sys.exit(main())
