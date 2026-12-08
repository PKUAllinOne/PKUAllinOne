import json

import pytest

from crawler.plib.client import StopCollection
from crawler.plib.storage import process_lock
from crawler.plib.sync import listing_url, parse_listing, synchronize

BASE = "https://example.org"
URL = BASE + "/materials"


def listing(ids, next_page=None):
    html = '<h1 class="plaza-switcher__title">资料广场</h1>'
    html += "".join(f'<a href="/material/{mid}?source=feed">资料</a>' for mid in ids)
    if next_page:
        html += f'<a rel="next" href="/materials?view=all&sort=newest&page={next_page}">下一页</a>'
    return html


def detail(title="试卷", description="资料说明"):
    return (f'<h1 class="material-detail__title">{title}</h1>'
            '<a href="/course/00132321">高等代数</a>'
            '<div class="material-detail__section">'
            f'<div class="prose">{description}</div></div>')


class Site:
    base = BASE

    def __init__(self, pages=None):
        self.pages = pages or {
            listing_url(URL, 1): listing([1], 2), listing_url(URL, 2): listing([2]),
            BASE + "/material/1": detail(), BASE + "/material/2": detail("另一份"),
        }
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        value = self.pages[url]
        if callable(value):
            value = value()
        if isinstance(value, Exception):
            raise value
        return value


def load(root, filename="sync-state.json"):
    return json.loads((root / "data/raw/plib" / filename).read_text("utf-8"))


def batch(root):
    return root / load(root, "current.json")["data_dir"] / "course"


def test_full_scan_reconciles_and_publishes(tmp_path):
    site = Site()
    report = synchronize(site, URL, tmp_path)
    assert report["complete"] and report["round"] == 2
    assert report["pages_scanned"] == 4 and report["discovered"] == 2
    assert len(site.calls) == 6  # 两轮列表+每个详情一次
    assert len((batch(tmp_path) / "materials.jsonl").read_text("utf-8").splitlines()) == 2
    assert report["absolute_snapshot_guaranteed"] is False
    assert (batch(tmp_path).parent / "metadata.jsonl").exists()


def test_new_sync_refreshes_changed_and_preserves_unchanged_ids(tmp_path):
    site = Site()
    synchronize(site, URL, tmp_path)
    first_batch = batch(tmp_path)
    first = first_batch.joinpath("chunks.jsonl").read_bytes()
    site.calls.clear()
    site.pages[BASE + "/material/1"] = detail("新版标题", "新版介绍")
    result = synchronize(site, URL, tmp_path)
    assert result["changed"] == ["plib:1"]
    assert result["unchanged"] == ["plib:2"]
    assert BASE + "/material/1" in site.calls
    assert first_batch.joinpath("chunks.jsonl").read_bytes() == first
    assert "新版介绍" in batch(tmp_path).joinpath("chunks.jsonl").read_text("utf-8")


def test_interruption_and_resume_does_not_repeat_completed_details(tmp_path):
    site = Site()
    site.pages[BASE + "/material/2"] = StopCollection("403 secret-cookie")
    with pytest.raises(StopCollection):
        synchronize(site, URL, tmp_path)
    state = load(tmp_path)
    assert state["checked"] == ["plib:1"]
    assert state["pending"] == ["plib:2"]
    assert not (tmp_path / "data/raw/plib/current.json").exists()
    assert "secret-cookie" not in json.dumps(state)
    site.pages[BASE + "/material/2"] = detail()
    site.calls.clear()
    assert synchronize(site, URL, tmp_path)["complete"]
    assert BASE + "/material/1" not in site.calls


def test_check_finds_new_item_without_third_round(tmp_path):
    site = Site()
    count = [0]

    def last_page():
        count[0] += 1
        return listing([2]) if count[0] == 1 else listing([2, 3])

    site.pages[listing_url(URL, 2)] = last_page
    site.pages[BASE + "/material/3"] = detail("新资料")
    result = synchronize(site, URL, tmp_path)
    assert result["round"] == 2 and result["discovered"] == 3
    assert result["check_added"] == ["plib:3"]
    assert count[0] == 2
    assert BASE + "/material/3" in site.calls


def test_missing_old_item_retained_pending_verification(tmp_path):
    site = Site()
    synchronize(site, URL, tmp_path)
    site.pages[listing_url(URL, 1)] = listing([1])
    result = synchronize(site, URL, tmp_path)
    assert result["not_seen_pending_verification"] == ["plib:2"]
    data = [json.loads(line) for line in batch(tmp_path).joinpath("materials.jsonl").read_text("utf-8").splitlines()]
    missing = next(r for r in data if r["material_id"] == "plib:2")
    assert missing["extra"]["index_status"] == "pending_verification"


@pytest.mark.parametrize("budget", [{"max_requests": 1}, {"max_pages": 1}])
def test_budget_stops_without_publishing(tmp_path, budget):
    with pytest.raises(StopCollection):
        synchronize(Site(), URL, tmp_path, **budget)
    assert not load(tmp_path)["complete"]
    assert not (tmp_path / "data/raw/plib/current.json").exists()


def test_duplicate_pagination_stops(tmp_path):
    site = Site()
    site.pages[listing_url(URL, 2)] = listing([1], 3)
    with pytest.raises(StopCollection, match="重复"):
        synchronize(site, URL, tmp_path)


@pytest.mark.parametrize("href", [
    "/materials?view=all&sort=newest&page=1", "/materials?view=all&sort=feed&page=2",
    "https://evil.org/materials?view=all&sort=newest&page=2",
])
def test_invalid_next_page_rejected(href):
    html = listing([1]) + f'<a rel="next" href="{href}">下一页</a>'
    with pytest.raises(StopCollection):
        parse_listing(html, URL, 1)


def test_freshness_policy_skips_recent_details(tmp_path):
    site = Site()
    synchronize(site, URL, tmp_path)
    site.calls.clear()
    result = synchronize(site, URL, tmp_path, recheck_hours=24)
    assert len(result["skipped_recent"]) == 2
    assert all("/material/" not in url for url in site.calls)


def test_failed_new_run_keeps_last_complete_pointer(tmp_path):
    site = Site()
    synchronize(site, URL, tmp_path)
    previous = load(tmp_path, "current.json")
    site.pages[BASE + "/material/1"] = StopCollection("403")
    with pytest.raises(StopCollection):
        synchronize(site, URL, tmp_path)
    assert load(tmp_path, "current.json") == previous


def test_scope_normalization_removes_recommendation_and_filters():
    assert listing_url(URL+"?sort=feed&course_id=1&recommendation_session=secret", 2) == (
        URL+"?view=all&sort=newest&page=2")


def test_process_lock_released_after_failure(tmp_path):
    path = tmp_path / "lock"
    with pytest.raises(ValueError), process_lock(path):
        raise ValueError("interrupt")
    with process_lock(path):
        pass


def test_missing_next_marker_with_future_page_is_not_terminal():
    html = listing([1]) + '<a href="/materials?view=all&sort=newest&page=2">2</a>'
    with pytest.raises(StopCollection, match="末页"):
        parse_listing(html, URL, 1)


def test_check_difference_is_reported_without_requiring_convergence(tmp_path):
    site = Site()
    counter = [0]

    def unstable():
        counter[0] += 1
        return listing([counter[0]])

    site.pages[listing_url(URL, 1)] = unstable
    site.pages[BASE + "/material/3"] = detail()
    result = synchronize(site, URL, tmp_path, max_rounds=3)
    assert result["complete"]
    assert result["check_added"] == ["plib:2"]
    assert result["check_absent"] == ["plib:1"]
    assert counter[0] == 2


def test_resume_mid_scan_rewinds_to_first_page(tmp_path):
    site = Site()
    with pytest.raises(StopCollection):
        synchronize(site, URL, tmp_path, max_requests=1)
    assert load(tmp_path)["page"] == 2
    site.calls.clear()
    synchronize(site, URL, tmp_path)
    assert site.calls[0] == listing_url(URL, 1)


def test_publication_failure_keeps_previous_batch(tmp_path, monkeypatch):
    import crawler.plib.sync as module
    site = Site()
    synchronize(site, URL, tmp_path)
    previous = load(tmp_path, "current.json")
    original = module.save_json

    def fail_pointer(path, value):
        if path.name == "current.json":
            raise OSError("synthetic disk error")
        return original(path, value)

    monkeypatch.setattr(module, "save_json", fail_pointer)
    with pytest.raises(OSError):
        synchronize(site, URL, tmp_path)
    assert load(tmp_path, "current.json") == previous
    monkeypatch.setattr(module, "save_json", original)
    assert synchronize(site, URL, tmp_path)["complete"]


def test_nested_lock_is_rejected(tmp_path):
    path = tmp_path / "lock"
    with process_lock(path), pytest.raises(RuntimeError), process_lock(path):
        pass


def test_checkpoint_transient_file_lock_retries_locally(tmp_path, monkeypatch):
    from crawler.plib import storage
    original = storage.os.replace
    attempts = []
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)

    def locked_twice(source, target):
        attempts.append(target)
        if len(attempts) < 3:
            raise PermissionError("synthetic file lock")
        original(source, target)

    monkeypatch.setattr(storage.os, "replace", locked_twice)
    target = tmp_path / "state.json"
    storage.save_json(target, {"complete": False})
    assert len(attempts) == 3
    assert json.loads(target.read_text("utf-8")) == {"complete": False}


def test_persistent_file_lock_preserves_previous_state(tmp_path, monkeypatch):
    from crawler.plib import storage
    target = tmp_path / "state.json"
    target.write_text('{"old":true}', "utf-8")
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)

    def locked(source, target):
        raise PermissionError("synthetic persistent lock")

    monkeypatch.setattr(storage.os, "replace", locked)
    with pytest.raises(PermissionError):
        storage.save_json(target, {"new": True})
    assert json.loads(target.read_text("utf-8")) == {"old": True}


@pytest.mark.parametrize("phase", ["scan", "details"])
def test_legacy_third_round_can_finish_without_new_listing_requests(tmp_path, phase):
    site = Site()
    synchronize(site, URL, tmp_path)
    path = tmp_path / "data/raw/plib/sync-state.json"
    state = load(tmp_path)
    state.update(complete=False, phase=phase, round=3, previous_seen=["plib:1", "plib:2"],
                 seen=["plib:1"] if phase == "scan" else ["plib:1", "plib:2"], pending=[])
    state.pop("collection_seen", None)
    path.write_text(json.dumps(state), "utf-8")
    (tmp_path / "data/raw/plib/current.json").unlink()
    site.calls.clear()
    result = synchronize(site, URL, tmp_path)
    assert result["complete"] and site.calls == []
    assert result["completion_policy"] == "one_collection_one_check"


def test_check_new_detail_failure_does_not_publish(tmp_path):
    site = Site()
    calls = [0]

    def last_page():
        calls[0] += 1
        return listing([2]) if calls[0] == 1 else listing([2, 3])

    site.pages[listing_url(URL, 2)] = last_page
    site.pages[BASE + "/material/3"] = StopCollection("403")
    with pytest.raises(StopCollection):
        synchronize(site, URL, tmp_path)
    assert not (tmp_path / "data/raw/plib/current.json").exists()
    assert load(tmp_path)["pending"] == ["plib:3"]


def test_local_schedule_runs_twice_then_stops_on_failure(tmp_path, monkeypatch):
    import sys

    from crawler.plib import schedule

    site = Site()
    monkeypatch.setattr(schedule, "__file__", str(tmp_path / "crawler/plib/schedule.py"))
    monkeypatch.setattr(sys, "argv", ["schedule"])
    monkeypatch.setenv("PLIB_LIST_URL", URL)
    monkeypatch.setenv("PLIB_SYNC_INTERVAL_HOURS", "12")
    monkeypatch.setenv("PLIB_RECHECK_HOURS", "168")
    monkeypatch.setattr(schedule, "Client", lambda: site)
    waits = []

    def advance(seconds):
        waits.append(seconds)
        if len(waits) == 1:
            site.pages[listing_url(URL, 2)] = listing([3])
            site.pages[BASE + "/material/3"] = detail("新资料")
        else:
            site.pages[listing_url(URL, 1)] = StopCollection("session expired")

    monkeypatch.setattr(schedule.time, "sleep", advance)
    assert schedule.main() == 1
    log = tmp_path / "data/raw/plib/scheduled-runs.jsonl"
    first, second, failed = map(json.loads, log.read_text("utf-8").splitlines())
    assert waits == [12 * 3600] * 2
    assert first["added"] == 2 and second["added"] == 1
    assert second["pending_verification"] == 1
    assert site.calls.count(BASE + "/material/1") == 1
    assert failed["status"] == "failed"
    assert load(tmp_path, "current.json")["run_id"] == second["run_id"]


def test_scheduled_batches_resume_timeout_and_publish(tmp_path, monkeypatch):
    import sys

    from crawler.plib import schedule

    site = Site()
    waits = []
    monkeypatch.setattr(schedule, "__file__", str(tmp_path / "crawler/plib/schedule.py"))
    monkeypatch.setattr(sys, "argv", ["schedule"])
    monkeypatch.setenv("PLIB_LIST_URL", URL)
    monkeypatch.setenv("PLIB_BATCH_DETAILS", "1")
    monkeypatch.setenv("PLIB_BATCH_WAIT_MINUTES", "2")
    monkeypatch.setenv("PLIB_TIMEOUT_RETRIES", "1")
    monkeypatch.setenv("PLIB_SYNC_INTERVAL_HOURS", "12")
    monkeypatch.setattr(schedule, "Client", lambda: site)

    def advance(seconds):
        waits.append(seconds)
        if len(waits) == 1:
            assert load(tmp_path)["pending"] == ["plib:2"]
            site.pages[BASE + "/material/2"] = TimeoutError()
        elif len(waits) == 2:
            assert not (tmp_path / "data/raw/plib/current.json").exists()
            site.pages[BASE + "/material/2"] = detail()
        else:
            site.pages[listing_url(URL, 1)] = TimeoutError()

    monkeypatch.setattr(schedule.time, "sleep", advance)
    assert schedule.main() == 1
    assert waits == [120, 120, 12 * 3600, 120]
    assert site.calls.count(BASE + "/material/1") == 1
    assert site.calls.count(BASE + "/material/2") == 2
    log = tmp_path / "data/raw/plib/scheduled-runs.jsonl"
    entries = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    assert [row["status"] for row in entries] == ["paused", "timeout", "complete", "timeout", "timeout"]
    assert load(tmp_path, "current.json")["run_id"] == entries[0]["run_id"] == entries[2]["run_id"]
