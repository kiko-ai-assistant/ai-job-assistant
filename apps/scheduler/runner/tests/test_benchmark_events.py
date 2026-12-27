import io
import json
import unittest
from contextlib import redirect_stdout
from uuid import uuid4

from kiko_runner.models import RunCounts, RunOutcome, RunRequest, Status
from kiko_runner.process import current_run_id
from kiko_runner.service import _Runs


class RunnerEvents(unittest.IsolatedAsyncioTestCase):
    async def capture_run(self, execute):
        runs = _Runs("vk", execute)
        run_id = uuid4()
        output = io.StringIO()
        with redirect_stdout(output):
            runs.start(RunRequest(run_id=run_id))
            await runs.active[1]
        started, finished = map(json.loads, output.getvalue().splitlines())
        self.assertEqual((started["event"], finished["event"]), ("run_started", "run_finished"))
        self.assertEqual(started["run_id"], str(run_id))
        self.assertEqual(finished["run_id"], str(run_id))
        self.assertGreaterEqual(finished["duration_seconds"], 0)
        return finished

    async def test_success(self):
        observed = []
        async def execute(args):
            observed.append(current_run_id.get())
            return RunOutcome(Status.SUCCEEDED, RunCounts(inserted=0, ignored=0), exit_code=0)
        finished = await self.capture_run(execute)
        self.assertEqual(observed, [finished["run_id"]])
        self.assertEqual(finished["exit_code"], 0)

    async def test_failure(self):
        async def execute(args):
            return RunOutcome(Status.FAILED, exit_code=2)
        finished = await self.capture_run(execute)
        self.assertEqual((finished["status"], finished["exit_code"]), ("failed", 2))
