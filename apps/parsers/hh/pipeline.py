import asyncio
import json
import logging
import os
import sys
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from config import AppConfig, BackendConfig
from exceptions import SinkError
from llm_extractor import LlmExtractionError, LlmExtractor
from models import RunStats
from scraper import HHScraper
from sink import BackendApiSink
from state import DeliveryState
from transformer import to_create_vacancy
from validation import VacancyValidator

logger = logging.getLogger(__name__)


class HHPipeline:
    def __init__(
        self,
        config: AppConfig,
        backend: BackendConfig,
        state: DeliveryState,
        scraper_factory: Callable[[], HHScraper],
        sink: BackendApiSink,
        llm_extractor: LlmExtractor | None = None,
    ) -> None:
        self.config = config
        self.backend = backend
        self.state = state
        self.scraper_factory = scraper_factory
        self.sink = sink
        self.llm_extractor = llm_extractor
        self.validator = VacancyValidator({"hh"})

    async def run_once(
        self, *, max_new: int | None = None, max_seconds: int | None = None,
        output: Path | None = None,
    ) -> dict:
        started = time.perf_counter()
        deadline = started + max_seconds if max_seconds else None
        stats = RunStats()
        scraper = self.scraper_factory()
        if deadline is not None:
            scraper.requests.deadline = deadline
        report = None if output else os.getenv("KIKO_RUN_RESULT_FILE")
        pending = []
        valid = invalid = llm_errors = inserted = ignored = 0
        processing = collection = detail = llm = backend = 0.0
        first_ack = first_insert = None
        budget_reached = False
        failed = True

        def checkpoint(status=None):
            if report:
                counts = {"inserted": inserted, "ignored": ignored}
                if status:
                    counts["status"] = status
                path = Path(report)
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(counts), encoding="utf-8")
                temp.replace(path)

        async def flush():
            nonlocal inserted, ignored, backend, first_ack, first_insert
            if not pending:
                return
            batch = pending.copy()
            pending.clear()
            before = time.perf_counter()
            try:
                timeout = self.backend.timeout_seconds
                if deadline:
                    timeout = min(timeout, 10)
                async with asyncio.timeout(timeout):
                    response = await self.sink.send_batch(batch)
            except TimeoutError as exc:
                raise SinkError("Backend batch timed out") from exc
            finally:
                backend += time.perf_counter() - before
            elapsed = time.perf_counter() - started
            if first_ack is None:
                first_ack = elapsed
            if response.inserted and first_insert is None:
                first_insert = elapsed
            inserted += response.inserted
            ignored += response.ignored
            self.state.confirm_batch(item.external_id for item in batch)
            checkpoint()

        try:
            if output:
                output.write_text("", encoding="utf-8")
            with closing(scraper.iter_vacancies(stats)) as vacancies:
                while max_new is None or valid < max_new:
                    if deadline and time.perf_counter() >= deadline:
                        budget_reached = True
                        break
                    fetch_started = time.perf_counter()
                    try:
                        raw = next(vacancies)
                    except StopIteration:
                        break
                    except TimeoutError:
                        budget_reached = True
                        break
                    finally:
                        now = time.perf_counter()
                        collection += now - fetch_started
                    item_started = scraper.detail_started or fetch_started
                    detail += now - item_started
                    if (
                        self.llm_extractor is not None
                        and not llm_errors
                        and (not raw.grade or not raw.employment_types)
                        and self.validator.accepts_description(raw.description)
                        and (not deadline or now < deadline)
                    ):
                        before = time.perf_counter()
                        try:
                            async with asyncio.timeout(
                                max(0, deadline - before) if deadline else None
                            ):
                                raw = await self.llm_extractor.enrich(raw)
                        except (LlmExtractionError, TimeoutError) as exc:
                            llm_errors += 1
                            logger.warning("Disabling LLM for the rest of the pass: %s", exc)
                        finally:
                            llm += time.perf_counter() - before
                        if llm_errors:
                            await flush()
                    try:
                        vacancy = to_create_vacancy(raw)
                    except ValueError as exc:
                        invalid += 1
                        logger.warning("Skipping vacancy %s: %s", raw.external_id, exc)
                        continue
                    result = self.validator.validate(vacancy)
                    if not result.is_valid:
                        invalid += 1
                        logger.warning("Skipping invalid vacancy %s: %s", vacancy.external_id,
                                       result.reasons)
                        continue
                    processing += time.perf_counter() - item_started
                    valid += 1
                    if output:
                        with output.open("a", encoding="utf-8") as preview:
                            payload = json.dumps(vacancy.to_payload_dict(), ensure_ascii=False)
                            preview.write(payload + "\n")
                        continue
                    pending.append(vacancy)
                    if len(pending) >= self.backend.batch_size or first_ack is None:
                        await flush()
            await flush()
            if deadline and time.perf_counter() >= deadline:
                budget_reached = True
            failed = bool(
                stats.blocked or stats.captcha or stats.mass_failure or stats.layout_errors
                or (stats.failed and not valid)
            )
        finally:
            elapsed = time.perf_counter() - started
            result = {
                **stats.to_dict(), "collected": stats.parsed, "valid": valid, "invalid": invalid,
                "llm_errors": llm_errors, "inserted": inserted, "ignored": ignored,
                "new_count": valid, "total_seconds": processing,
                "average_seconds": processing / valid if valid else None,
                "collection_seconds": collection, "detail_seconds": detail,
                "llm_seconds": llm, "backend_seconds": backend,
                "pass_seconds": elapsed, "first_ack_seconds": first_ack,
                "first_insert_seconds": first_insert, "budget_reached": budget_reached,
                "pass_failed": failed, "dry_run": output is not None,
            }
            print(json.dumps({**result, "event": "vacancy_metrics", "parser": "hh",
                              "run_id": os.getenv("KIKO_RUN_ID")}), file=sys.stderr, flush=True)
            checkpoint("failed" if failed else None)
        return result
