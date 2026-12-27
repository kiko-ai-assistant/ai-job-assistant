import argparse
import asyncio
import json
import logging
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from alerts import Alerter
from config import CONFIG, AppConfig, BackendConfig, LlmConfig
from exceptions import SinkError
from llm_extractor import LlmExtractor
from logging_setup import setup_logging
from pipeline import HHPipeline
from request_manager import RequestManager
from scheduler import ScheduledRunner
from scraper import HHScraper
from sink import BackendApiSink
from state import DeliveryState
from unavailable_registry import UnavailableRegistry


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="HH vacancy scraper")
    parser.add_argument(
        "--groups",
        nargs="+",
        choices=("it", "management", "marketing"),
        default=None,
        help="Search groups to run",
    )
    parser.add_argument("--area", default=None, help="HH area id")
    parser.add_argument(
        "--employment",
        choices=("full", "part", "project", "volunteer", "probation"),
        default=None,
    )
    parser.add_argument("--pages", type=int, default=None)
    parser.add_argument("--state", default=None, help="SQLite delivery-state path")
    parser.add_argument(
        "--mode",
        choices=("dev", "scheduler"),
        default="dev",
        help="Run continuously in dev mode or execute one scheduled pass",
    )
    parser.add_argument("--run-once", action="store_true", help="Execute exactly one pass")
    parser.add_argument("--max-new", type=int)
    parser.add_argument("--max-seconds", type=int)
    parser.add_argument("--batch-size", type=int)
    parser.add_argument(
        "--output", type=Path, help="Write one local JSONL preview without delivery"
    )
    args = parser.parse_args(argv)
    for name in ("max_new", "max_seconds", "batch_size"):
        value = getattr(args, name)
        if value is not None and value < 1:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.output and (args.mode != "dev" or not args.run_once):
        parser.error("--output requires --mode dev --run-once")
    if args.pages is not None and args.pages <= 0:
        parser.error("--pages must be positive")
    return args


def build_config(args: argparse.Namespace) -> AppConfig:
    search = CONFIG.search
    storage = CONFIG.storage

    if args.groups is not None:
        search = replace(search, enabled_groups=tuple(args.groups))
    if args.area is not None:
        search = replace(search, area=args.area)
    if args.employment is not None:
        search = replace(search, employment=args.employment)
    if args.pages is not None:
        search = replace(search, pages_override=args.pages)
    if args.state is not None:
        storage = replace(storage, state_path=args.state)

    return replace(CONFIG, search=search, storage=storage)


def create_pipeline(
    config: AppConfig,
    backend: BackendConfig,
    state: DeliveryState,
    logger: logging.Logger,
    llm_extractor: LlmExtractor | None = None,
) -> HHPipeline:
    def scraper_factory() -> HHScraper:
        return HHScraper(
            config,
            RequestManager(config.request, logger),
            state,
            UnavailableRegistry(config.storage.unavailable_path),
            Alerter(config.alerts, logger),
            logger,
        )

    return HHPipeline(
        config,
        backend,
        state,
        scraper_factory,
        BackendApiSink(backend.base_url, backend.api_key, backend.timeout_seconds),
        llm_extractor,
    )


async def run(
    config: AppConfig, backend: BackendConfig, mode: str, logger: logging.Logger,
    *, max_new: int | None = None, max_seconds: int | None = None, output: Path | None = None,
) -> int:
    llm_config = LlmConfig.from_env()
    async with AsyncExitStack() as stack:
        if output is not None:
            directory = Path(stack.enter_context(TemporaryDirectory()))
            storage = replace(config.storage, state_path=str(directory / "preview.sqlite"),
                              unavailable_path=str(directory / "unavailable.json"))
            config = replace(config, storage=storage)
        state = stack.enter_context(
            DeliveryState.open(config.storage.state_path, backend.base_url, "hh")
        )
        llm_extractor = None
        if llm_config is not None:
            client = await stack.enter_async_context(httpx.AsyncClient())
            llm_extractor = LlmExtractor(llm_config, client)
        pipeline = create_pipeline(config, backend, state, logger, llm_extractor)
        stack.push_async_callback(pipeline.sink.close)
        run_pass = partial(
            pipeline.run_once, max_new=max_new, max_seconds=max_seconds, output=output
        )
        runner = ScheduledRunner(run_pass, config.scheduler.poll_interval_seconds)
        stats = await runner.run_once() if mode == "scheduler" else await runner.start()
        if stats is not None:
            logger.info("Run stats: %s", json.dumps(stats, ensure_ascii=False))
            if stats["pass_failed"]:
                return 1
            if stats["budget_reached"]:
                return 124
            if stats["invalid"] and not (stats["valid"] or stats["fresh_skipped"]):
                return 3
        return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logger = setup_logging()
    try:
        config = build_config(args)
        backend = (
            BackendConfig("http://preview.invalid", "") if args.output else BackendConfig.from_env()
        )
        if args.batch_size is not None:
            backend = replace(backend, batch_size=args.batch_size)
        mode = "scheduler" if args.run_once else args.mode
        return asyncio.run(run(
            config, backend, mode, logger, max_new=args.max_new,
            max_seconds=args.max_seconds, output=args.output,
        ))
    except KeyboardInterrupt:
        return 0
    except (SinkError, ValueError, OSError) as exc:
        logger.error("Run failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
