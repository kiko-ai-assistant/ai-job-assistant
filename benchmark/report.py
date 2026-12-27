"""Render reports using only recorded values (missing values stay blank)."""
import csv
import json
from statistics import fmean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MIB = 1024 ** 2


def table(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def write_report(output, targets, samples, records, error):
    parsers = {k for k, v in targets.items() if "runs" in v}
    groups = {"parsers": parsers, "services": targets.keys() - parsers, "system": set(targets)}
    series = {k: [] for k in targets}
    totals = {k: [] for k in groups}
    runs = []
    for (parser, rid), events in records.items():
        end = events.get("run_finished", {})
        timing = events.get("vacancy_metrics", {})
        runs.append(dict(parser=parser, run_id=rid, started=events["run_started"]["timestamp"],
                         finished=end.get("timestamp"), status=end.get("status", "running"),
                         seconds=end.get("duration_seconds"), exit_code=end.get("exit_code"),
                         new_count=timing.get("new_count"), total_seconds=timing.get("total_seconds"),
                         average_seconds=timing.get("average_seconds")))
    def active_during(begin, end):
        return {r["parser"] for r in runs if r["started"] <= begin and
                (r["finished"] is None or end <= r["finished"])}
    raw = []
    overlap = []
    for begin, end, phase, values in samples:
        timestamp = (begin + end) / 2
        active = active_during(begin, end)
        if phase == "workload":
            phase = "active" if active else "waiting"
        for name, value in values.items():
            series[name].append((timestamp, phase, value))
            raw.append(dict(begin=begin, end=end, timestamp=timestamp, phase=phase, component=name, bytes=value))
        for group, members in groups.items():
            required = {k for k in members if phase != "idle" or not targets[k].get("delayed")}
            if required and required <= values.keys():
                totals[group].append((timestamp, phase, sum(values[k] for k in required)))
        if active == parsers and values.keys() == targets.keys():
            overlap.append(sum(values.values()))

    summaries = []
    for kind, collection in (("container", series), ("group", totals)):
        for name, points in collection.items():
            def values_for(phase):
                return [value for _, label, value in points if label == phase]
            idle, active, post = map(values_for, ("idle", "active", "post"))
            summaries.append(dict(kind=kind, component=name, idle_mean_bytes=fmean(idle) if idle else None,
                                  active_mean_bytes=fmean(active) if active else None,
                                  active_peak_bytes=max(active, default=None),
                                  post_bytes=post[-1] if post else None))
    if not error and not overlap:
        error = "No complete RAM sample during simultaneous execution of all parsers"
    post = [begin for begin, _, phase, _ in samples if phase == "post"]
    ends = [r["finished"] for r in runs if r["finished"] is not None]
    post_delay = post[0] - max(ends) if post and ends else None
    summary = dict(post_sample_delay_seconds=post_delay, error=error, simultaneous_peak_bytes=max(overlap, default=None),
                   memory=summaries, runs=runs)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    table(output / "memory_samples.csv", ["begin", "end", "timestamp", "phase", "component", "bytes"], raw)
    table(output / "memory_summary.csv", list(summaries[0]), summaries)
    table(output / "parser_performance.csv", ["parser","run_id","started","finished","status","seconds",
          "exit_code","new_count","total_seconds","average_seconds"], runs)

    def save(fig, filename):
        fig.tight_layout()
        fig.savefig(output / filename, dpi=140)
        plt.close(fig)

    origin = samples[0][0] if samples else 0
    for collection, filename in ((series, "memory_timeline.png"), (totals, "total_memory_timeline.png")):
        fig, ax = plt.subplots(figsize=(10, 5))
        for name, points in collection.items():
            ax.plot([t-origin for t, _, _ in points], [v/MIB for _, _, v in points], label=name)
        if runs:
            ax.axvline(min(r["started"] for r in runs)-origin, color="gray", ls="--", label="First start")
            ends = [r["finished"] for r in runs if r["finished"] is not None]
            if ends:
                ax.axvline(max(ends)-origin, color="black", ls=":", label="Last finish")
        ax.set(xlabel="Elapsed time (s)", ylabel="Container memory (MiB)")
        ax.legend(fontsize="small")
        save(fig, filename)
    fig, ax = plt.subplots(figsize=(10, 5))
    for offset, (field, label) in enumerate((("idle_mean_bytes", "Idle mean"),
                                             ("active_peak_bytes", "Active peak"), ("post_bytes", "Post"))):
        for i, row in enumerate(summaries[:len(targets)]):
            if row[field] is not None:
                ax.bar(i + (offset-1)*0.24, row[field]/MIB, width=0.24, color=f"C{offset}",
                       label=label if i == 0 else None)
    ax.set_xticks(range(len(targets)), list(targets), rotation=30)
    ax.set_ylabel("Memory (MiB)")
    ax.legend()
    save(fig, "memory_comparison.png")
    for vacancy, filename in ((True, "vacancy_processing_time.png"), (False, "parser_execution_time.png")):
        fig, ax = plt.subplots(figsize=(9, 4))
        if vacancy:
            names = [k for k in targets if targets[k].get("vacancy_metrics")]
            values = []
            for name in names:
                measured = [r for r in runs if r["parser"] == name and r["new_count"] is not None]
                count = sum(r["new_count"] for r in measured)
                values.append(1000*sum(r["total_seconds"] for r in measured)/count if count else None)
        else:
            names = [f"{r['parser']}\n{r['run_id'][:8]}" for r in runs]
            values = [r["seconds"] for r in runs]
        for i, value in enumerate(values):
            if value is None:
                ax.text(i, 0, "N/A", ha="center")
            else:
                ax.bar(i, value)
        ax.set_xticks(range(len(names)), names)
        ax.set_ylabel("Mean time per new vacancy (ms)" if vacancy else "Task duration (s)")
        save(fig, filename)
    return error
