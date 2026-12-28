import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import monitor
from report import write_report


class MonitorTests(unittest.TestCase):
    def test_discovery_lists_every_missing_name(self):
        client = Mock()
        client.containers.list.return_value = []
        with self.assertRaisesRegex(ValueError, "api, web"):
            monitor.discover(client, {"backend": {"name": "api"}, "frontend": {"name": "web"}})
        client.containers.list.assert_called_once_with(all=True)

    def test_config_validates_names_and_sampling(self):
        import yaml
        example = Path(monitor.__file__).with_name("benchmark.yaml")
        cfg = monitor.load_config(example)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "benchmark.yaml"
            cfg["sample_seconds"] = 0
            path.write_text(yaml.safe_dump(cfg))
            with self.assertRaisesRegex(ValueError, "sample_seconds"):
                monitor.load_config(path)
            cfg["sample_seconds"] = 1
            cfg["containers"]["db"]["name"] = cfg["containers"]["backend"]["name"]
            path.write_text(yaml.safe_dump(cfg))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                monitor.load_config(path)

    def test_memory_cgroup_versions(self):
        for field in ("total_inactive_file", "inactive_file"):
            c = Mock()
            c.stats.return_value = {"memory_stats": {"usage": 1000, "stats": {field: 300}}}
            self.assertEqual(monitor.memory(c), 700)

    def test_log_filtering_and_replay(self):
        c = Mock()
        run = {"parser": "vk", "run_id": "current", "timestamp": 10}
        entries = [dict(run, run_id="old", event="run_started", timestamp=2),
                   dict(run, event="run_started"), dict(run, event="run_finished")]
        c.logs.return_value = b"plain text\n[]\n" + b"\n".join(json.dumps(e).encode() for e in entries)
        records = {}
        for _ in range(2):
            monitor.ingest(records, "vk", monitor.events(c, 5, "vk"), 5)
        self.assertEqual(list(records), [("vk", "current")])
        self.assertTrue(monitor.finished(records, {"vk": {"runs": 1}}))
        self.assertFalse(monitor.finished(records, {"vk": {"runs": 2}}))

    def test_report_sums_at_each_sample_and_marks_zero_count(self):
        targets = {"vk": {"runs": 1, "vacancy_metrics": True}, "web": {}}
        records = {("vk", "abc"): {"run_started": {"timestamp": 1},
                   "run_finished": {"timestamp": 4, "duration_seconds": 3, "status": "succeeded"},
                   "vacancy_metrics": {"new_count": 0, "total_seconds": 0, "average_seconds": None}}}
        samples = [(0,0,"idle",{"vk":10,"web":5}), (2,2,"workload",{"vk":80,"web":5}),
                   (3,3,"workload",{"vk":10,"web":60}), (5,5,"post",{"vk":20,"web":8})]
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertIsNone(write_report(path, targets, samples, records, None))
            summary = json.loads((path / "summary.json").read_text())
            self.assertEqual(summary["simultaneous_peak_bytes"], 85)
            self.assertIsNone(summary["runs"][0]["average_seconds"])
            self.assertEqual(len(list(path.glob("*.png"))), 5)
            self.assertEqual(len(list(path.glob("*.csv"))), 3)

    def test_fake_lifecycle(self):
        cfg = dict(sample_seconds=.001, startup_timeout_seconds=1, active_timeout_seconds=1,
                   idle_seconds=.002, containers={"vk":{"runs":1},"scheduler":{"delayed":True}})
        c = Mock()
        c.attrs = {"State": {"Running": True}}
        c.stats.return_value = {"memory_stats": {"usage": 15}}
        e = dict(parser="vk", run_id="unique", timestamp=monitor.time.time()+1)
        c.logs.return_value = b"\n".join(json.dumps(dict(e, event=kind, status="succeeded")).encode()
                                        for kind in ("run_started", "run_finished"))
        samples = []
        with TemporaryDirectory() as tmp:
            monitor.observe(cfg, {"vk":c, "scheduler":c}, samples, {}, Path(tmp))
            self.assertTrue((Path(tmp)/"idle_complete").exists())
        self.assertEqual(samples[-1][2], "post")
        self.assertNotIn("scheduler", samples[0][3])
        self.assertIn("scheduler", samples[-1][3])

    def observe_hh(self, status="partial", exit_code=124, metrics=True):
        cfg = dict(sample_seconds=.001, startup_timeout_seconds=1, active_timeout_seconds=1,
                   idle_seconds=.001, containers={"hh": {"runs": 1, "vacancy_metrics": True}})
        container = Mock()
        container.attrs = {"State": {"Running": True}}
        container.stats.return_value = {"memory_stats": {"usage": 100}}
        start = 100.0
        job = dict(parser="hh", run_id="limited")
        entries = [
            dict(job, event="run_started", timestamp=start),
            dict(job, event="run_finished", timestamp=start + 90, duration_seconds=90,
                 status=status, exit_code=exit_code),
        ]
        if metrics:
            entries.insert(1, dict(job, event="vacancy_metrics", new_count=2,
                                   total_seconds=4, average_seconds=2))
        container.logs.side_effect = [
            json.dumps(entries[0]).encode(),
            b"\n".join(json.dumps(e).encode() for e in entries),
        ]
        samples, records = [], {}
        with patch.object(monitor.time, "time", return_value=start):
            monitor.observe(cfg, {"hh": container}, samples, records, None)
        return cfg["containers"], samples, records

    def test_partial_run_keeps_metrics_and_status_in_both_reports(self):
        targets, samples, records = self.observe_hh()
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertIsNone(write_report(path, targets, samples, records, None))
            summary = json.loads((path / "summary.json").read_text())
            self.assertEqual(summary["runs"][0]["status"], "partial")
            self.assertEqual(summary["runs"][0]["new_count"], 2)
            with (path / "parser_performance.csv").open(newline="") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual((row["status"], row["exit_code"]), ("partial", "124"))

    def test_partial_still_requires_metrics_and_failure_is_fatal(self):
        with self.assertRaisesRegex(ValueError, "missing vacancy metrics"):
            self.observe_hh(metrics=False)
        with self.assertRaisesRegex(ValueError, "hh/limited: failed"):
            self.observe_hh(status="failed", exit_code=1)

    def test_timeout_preserves_samples(self):
        cfg = dict(sample_seconds=.001, startup_timeout_seconds=1, active_timeout_seconds=.005,
                   idle_seconds=.001, containers={"vk":{"runs":1}})
        c = Mock()
        c.attrs = {"State": {"Running": True}}
        c.logs.return_value = b""
        c.stats.return_value = {"memory_stats": {"usage": 10}}
        samples = []
        with self.assertRaises(TimeoutError):
            monitor.observe(cfg, {"vk":c}, samples, {}, None)
        self.assertEqual(samples[0][2], "idle")
