import io
import json
import unittest
from contextlib import redirect_stderr
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from yandex_parser import runner


class VacancyMetrics(unittest.IsolatedAsyncioTestCase):
    async def test_only_locally_new_valid_rows_are_timed(self):
        args = SimpleNamespace(**dict.fromkeys(runner.FIELDS.values()), text=None, fast_track=False,
                               max_seconds=None, max_new=None, batch_size=10)
        async def listings(params):
            for i in (1, 2, 2, 3):
                yield {"id": i}
        source = SimpleNamespace(listings=listings, detail=AsyncMock(return_value=("url", "html")))
        delivery = Mock()
        delivery.contains.side_effect = lambda key: key == "1"
        delivery.send = AsyncMock()
        entry = {"published_at": datetime.now(UTC).isoformat()}
        with (patch.object(runner, "vacancy", return_value=entry),
              patch.object(runner, "perf_counter_ns", side_effect=[0, 2_000_000, 4_000_000, 8_000_000]),
              redirect_stderr(output := io.StringIO())):
            self.assertEqual(await runner.collect(args, source, delivery=delivery), 0)
        event = json.loads(output.getvalue())
        self.assertEqual(event["new_count"], 2)
        self.assertAlmostEqual(event["total_seconds"], .006)
        self.assertAlmostEqual(event["average_seconds"], .003)
