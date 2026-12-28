import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

import main
import scraper
from config import AppConfig, BackendConfig, LlmConfig
from llm_extractor import LlmExtractor
from models import BatchCreateVacanciesResponse, Vacancy
from pipeline import HHPipeline
from state import DeliveryState


def vacancy(key, grade="senior"):
    now = datetime.now(UTC)
    return Vacancy(
        external_id=key, source="hh.ru", title="Python Developer", company="Example",
        salary_text=None, location=None, description="Useful description. " * 22,
        url=f"https://hh.ru/vacancy/{key}",
        created_at=(now - timedelta(hours=1)).isoformat(), parsed_at=now.isoformat(),
        grade=grade, employment_types=["remote"],
    )


def make_scraper(monkeypatch, state, cards, events):
    def get(url):
        events.append("search" if "search/" in url else url.rsplit("/", 1)[-1])
        return SimpleNamespace(status=200)

    monkeypatch.setattr(scraper, "parse_search_page", lambda page: cards)
    monkeypatch.setattr(scraper, "enrich_vacancy", lambda item, page: item)
    return scraper.HHScraper(
        AppConfig(), SimpleNamespace(get=get), state, SimpleNamespace(flush=lambda: None),
        None, logging.getLogger("test"),
    )


@pytest.mark.parametrize("failure", ["timeout", "quota"])
def test_streams_and_keeps_delivery_on_llm_failure(tmp_path, monkeypatch, failure):
    events = []
    oversized = vacancy("5", None)
    oversized.description = "x" * 2501
    cards = [vacancy("1"), oversized, vacancy("2", None), vacancy("3"), vacancy("4")]

    def model(request):
        events.append("llm")
        if failure == "quota":
            return httpx.Response(429)
        raise httpx.ReadTimeout("slow model", request=request)

    async def send(batch):
        events.append("send:" + batch[0].external_id)
        return BatchCreateVacanciesResponse(inserted=1, ignored=0)

    async def scenario():
        with DeliveryState.open(tmp_path / "pass.db", "test", "hh") as state:
            async with httpx.AsyncClient(transport=httpx.MockTransport(model)) as client:
                pipe = HHPipeline(
                    AppConfig(), BackendConfig("http://test", "fake", batch_size=1), state,
                    lambda: make_scraper(monkeypatch, state, cards, events),
                    SimpleNamespace(send_batch=send),
                    LlmExtractor(LlmConfig(api_key="test", model="test"), client),
                )
                result = await pipe.run_once(max_new=2, max_seconds=90)
                assert state.contains("1") and state.contains("3")
                assert not state.contains("2") and not state.contains("4")
                assert events == ["search", "1", "send:1", "5", "2", "llm", "3", "send:3"]
                assert result["valid"] == result["inserted"] == 2
                assert result["llm_errors"] == 1 and result["invalid"] == 2
                assert result["first_insert_seconds"] is not None
                assert result["average_seconds"] == result["total_seconds"] / 2

    asyncio.run(scenario())


def test_budget_flushes_pending_valid_rows_and_reports_partial(tmp_path, monkeypatch, capsys):
    report = tmp_path / "result.json"
    monkeypatch.setenv("KIKO_RUN_RESULT_FILE", str(report))
    monkeypatch.setenv("KIKO_RUN_ID", "test-pass")
    monkeypatch.setenv("BACKEND_URL", "http://backend.test/api/v1")
    monkeypatch.setenv("PARSER_API_KEY", "fake")
    for key in ("LLM_API_KEY", "LLM_MODEL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    def stream(self, stats):
        stats.parsed += 1
        yield vacancy("44")
        stats.parsed += 1
        yield vacancy("45")
        raise TimeoutError("pass deadline")

    async def send(self, batch):
        return BatchCreateVacanciesResponse(inserted=0, ignored=len(batch))

    monkeypatch.setattr(scraper.HHScraper, "iter_vacancies", stream)
    monkeypatch.setattr(main.BackendApiSink, "send_batch", send)
    code = main.main(["--mode", "scheduler", "--state", str(tmp_path / "db"), "--max-seconds", "1"])
    assert code == 124
    assert json.loads(report.read_text()) == {"inserted": 0, "ignored": 2}
    records = [json.loads(line) for line in capsys.readouterr().err.splitlines()
               if line.startswith("{")]
    event = next(r for r in records if r["event"] == "vacancy_metrics")
    assert event["new_count"] == 2 and event["run_id"] == "test-pass"
    assert event["first_ack_seconds"] is not None and event["first_insert_seconds"] is None


def test_preview_is_one_pass_without_delivery_or_state(tmp_path, monkeypatch):
    def stream(self, stats):
        stats.parsed += 1
        yield vacancy("123")

    monkeypatch.setattr(scraper.HHScraper, "iter_vacancies", stream)
    for name in ("BACKEND_URL", "PARSER_API_KEY", "LLM_API_KEY", "LLM_MODEL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    output = tmp_path / "items.jsonl"
    state = tmp_path / "state.db"
    assert main.main(["--mode", "dev", "--run-once", "--output", str(output),
                      "--state", str(state)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["external_id"] == "123"
    assert not state.exists()


@pytest.mark.parametrize("flag", ["--max-new", "--max-seconds", "--batch-size"])
def test_rejects_bad_limits(flag):
    with pytest.raises(SystemExit):
        main.parse_args([flag, "0"])
