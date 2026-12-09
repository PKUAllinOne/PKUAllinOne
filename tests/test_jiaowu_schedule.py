"""Offline scheduler behavior: bounded runs, fail-closed config, and clear exits."""
import json
import os
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock

import pytest

from crawler.jiaowu import schedule


@pytest.fixture
def config(tmp_path):
    return schedule.Config.from_env({"JIAOWU_STATE_DIR": str(tmp_path / "state")}, tmp_path)


def test_disabled_does_not_crawl_or_create_state(monkeypatch, config):
    refresh = Mock()
    monkeypatch.setattr(schedule, "_refresh", refresh)
    assert schedule.run_once(config) == "disabled"
    refresh.assert_not_called()
    assert not config.workspace.exists()


def test_auto_ingest_rejected_before_crawl(monkeypatch, config):
    refresh = Mock()
    monkeypatch.setattr(schedule, "_refresh", refresh)
    with pytest.raises(ValueError, match="retire_documents"):
        schedule.run_once(replace(config, enabled=True, auto_ingest=True))
    refresh.assert_not_called()


@pytest.mark.parametrize("name,value", [
    ("JIAOWU_SYNC_ENABLED", "maybe"), ("JIAOWU_AUTO_INGEST", "yes"),
    ("JIAOWU_SYNC_INTERVAL_HOURS", "0"), ("JIAOWU_BATCH_WAIT_MINUTES", "-1"),
    ("JIAOWU_INTERVAL_SECONDS", "0.5"), ("JIAOWU_LIST_RECHECK_HOURS", "nan"),
    ("JIAOWU_ARTICLE_RECHECK_HOURS", "inf"), ("JIAOWU_BATCH_REQUESTS", "1.5"),
    ("JIAOWU_MAX_FILE_BYTES", "0"), ("JIAOWU_RETRY_HOURS", "bad"),
])
def test_invalid_config_rejected(name, value, tmp_path):
    with pytest.raises(ValueError, match=name):
        schedule.Config.from_env({name: value}, tmp_path)


@pytest.mark.parametrize("global_value,domain_value,enabled", [
    (None, "true", True), (None, "false", False),
    ("false", "true", False), ("true", "false", False), ("true", "true", True),
])
def test_global_switch_can_disable_but_not_enable_domain(
        tmp_path, global_value, domain_value, enabled):
    env = {"JIAOWU_SYNC_ENABLED": domain_value}
    if global_value is not None:
        env["CRAWL_SCHEDULE_ENABLED"] = global_value
    assert schedule.Config.from_env(env, tmp_path).enabled == enabled


def test_run_log_uses_refresh_counters_and_safe_failure_details(monkeypatch, config):
    monkeypatch.setattr(schedule, "_refresh", Mock(side_effect=[{
        "status": "complete", "run_id": "run-2", "requests_this_batch": 7,
        "bytes_this_batch": 900, "data_dir": "runs/run-2/clean",
        "publication": {"added": 2, "changed": 1, "unchanged": 10, "metadata_changed": 3},
    }, {"status": "failed", "failure": {
        "phase": "clean_validate", "reason": "ValueError: secret-credential-must-not-appear",
    }}]))
    config = replace(config, enabled=True)
    assert schedule.run_once(config) == "complete"
    assert schedule.run_once(config) == "failed"
    text = (config.workspace / "scheduled-runs.jsonl").read_text("utf-8")
    success, failure = [json.loads(line) for line in text.splitlines()]
    assert success["requests_this_batch"] == 7 and success["bytes_this_batch"] == 900
    assert success["data_dir"] == "runs/run-2/clean" and success["metadata_changed"] == 3
    assert [success[key] for key in ("added", "changed", "unchanged")] == [2, 1, 10]
    assert failure["phase"] == "clean_validate" and failure["reason"] == "ValueError"
    assert "latest-report.json" in failure["note"] and "secret-credential" not in text


def test_partial_batch_and_failure_are_logged_without_exception_secrets(monkeypatch, config):
    refresh = Mock(side_effect=[{"status": "paused", "run_id": "run-1", "pending": 2},
                               OSError("secret-credential-must-not-appear")])
    monkeypatch.setattr(schedule, "_refresh", refresh)
    config = replace(config, enabled=True)
    assert schedule.run_once(config) == "paused"
    assert schedule.run_once(config) == "failed"
    text = (config.workspace / "scheduled-runs.jsonl").read_text("utf-8")
    entries = [json.loads(line) for line in text.splitlines()]
    assert [entry["status"] for entry in entries] == ["paused", "failed"]
    assert entries[0]["pending"] == 2 and entries[1]["reason"] == "OSError"
    assert "secret-credential" not in text


def setup_main(monkeypatch, config):
    monkeypatch.setattr(schedule, "load_dotenv", Mock())
    monkeypatch.setattr(schedule.Config, "from_env", Mock(return_value=config))
    monkeypatch.setattr(schedule, "scheduler_lock", lambda workspace: nullcontext())


def test_once_runs_one_bounded_batch(monkeypatch, config):
    setup_main(monkeypatch, replace(config, enabled=True))
    run = Mock(return_value="paused")
    monkeypatch.setattr(schedule, "run_once", run)
    sleep = Mock()
    monkeypatch.setattr(schedule.time, "sleep", sleep)
    assert schedule.main(["--once"]) == 0
    assert run.call_count == 1
    sleep.assert_not_called()


def test_loop_waits_for_batch_then_cycle_and_stops_on_failure(monkeypatch, config):
    setup_main(monkeypatch, replace(config, enabled=True))
    run = Mock(side_effect=["paused", "complete", "noop", "failed"])
    monkeypatch.setattr(schedule, "run_once", run)
    sleep = Mock()
    monkeypatch.setattr(schedule.time, "sleep", sleep)
    assert schedule.main([]) == 1
    assert [call.args[0] for call in sleep.call_args_list] == [300, 86400, 86400]


def test_explicit_missing_env_rejected(tmp_path):
    with pytest.raises(SystemExit) as exc:
        schedule.main(["--once", "--env-file", str(tmp_path / "missing.env")])
    assert exc.value.code == 2


def test_lock_failure_does_not_start_refresh(monkeypatch, config):
    setup_main(monkeypatch, replace(config, enabled=True))
    monkeypatch.setattr(schedule, "scheduler_lock", Mock(side_effect=RuntimeError("busy")))
    run = Mock()
    monkeypatch.setattr(schedule, "run_once", run)
    assert schedule.main(["--once"]) == 1
    run.assert_not_called()


def test_explicit_env_file_respects_existing_environment(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.startswith("JIAOWU_") or name == "CRAWL_SCHEDULE_ENABLED":
            monkeypatch.delenv(name)
    env_file = tmp_path / "task.env"
    env_file.write_text("JIAOWU_SYNC_ENABLED=false\nJIAOWU_BATCH_REQUESTS=7\n", "utf-8")
    monkeypatch.setenv("JIAOWU_SYNC_ENABLED", "true")
    monkeypatch.setenv("JIAOWU_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(schedule, "scheduler_lock", lambda workspace: nullcontext())
    run = Mock(return_value="noop")
    monkeypatch.setattr(schedule, "run_once", run)
    try:
        assert schedule.main(["--env-file", str(env_file), "--once"]) == 0
        config = run.call_args.args[0]
        assert config.enabled and config.max_requests == 7
    finally:
        # load_dotenv does not run through monkeypatch, so clean up its added variable.
        monkeypatch.delenv("JIAOWU_BATCH_REQUESTS", raising=False)


def test_refresh_calls_collector_with_configured_budgets(monkeypatch, config):
    from crawler.jiaowu import refresh

    run = Mock(return_value={"status": "paused"})
    monkeypatch.setattr(refresh, "run", run)
    config = replace(config, max_requests=17, max_bytes=1234, max_total_bytes=5678,
                     list_recheck_hours=12, article_recheck_hours=48,
                     attachment_recheck_hours=240, retry_hours=2)
    assert schedule._refresh(config) == {"status": "paused"}
    assert run.call_args.args == (config.workspace,)
    assert run.call_args.kwargs == {
        "bootstrap_checkpoint": config.bootstrap_checkpoint,
        "bootstrap_clean": config.bootstrap_clean, "delay": 1,
        "max_requests": 17, "max_bytes": 1234, "max_total_bytes": 5678,
        "list_recheck_hours": 12, "article_recheck_hours": 48,
        "attachment_recheck_hours": 240, "retry_hours": 2,
    }
