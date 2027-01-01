"""Repository regressions for exact-source retry deadline persistence. No upstream I/O."""
import json
import time
import pytest
from classcatalog.seats import SeatRefreshService, SeatUnverifiedEmptyGridError, SeatInventoryMismatchError
from classcatalog.repository import CourseRepository
from test_seat_subject_session_reuse import fixture
from test_seat_empty_recovery import _service, _mock_parser, FakeClient, URL, NUMBERS


def fail(s, url, status='recent_subject_offering_not_unique_or_missing'):
    source = s._sources[url]
    exc = SeatUnverifiedEmptyGridError(course_code=source.course_codes[0], term=source.recovery_term,
        expected_class_numbers=set(source.schedule_to_term), recovery_status=status)
    s._record_source_failure(url, source, exc, duration_seconds=2.0)
    return s._source_retry_after[url]


def write_checkpoint(s):
    s._flush_cache(force=True)
    return json.loads(s._retry_checkpoint_path.read_text(encoding='utf-8'))


def test_restart_preserves_deadline_not_inventory_or_freshness(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    url = urls[2]
    deadline = fail(s, url)
    before = dict(s._records)
    checkpoint = write_checkpoint(s)
    original_cache = json.loads(s.cache_path.read_text(encoding='utf-8'))
    assert set(original_cache) == {'schema_version', 'updated_at', 'sections', 'sources'}
    assert len(checkpoint['deadlines']) == 1
    r, _ = fixture(tmp_path, monkeypatch)
    assert r._source_retry_after[url] == deadline
    assert r._records == before
    assert url not in r._source_last_success
    assert url not in r._inventory_retry_sources
    assert url not in r._failure_history
    assert url not in r._source_failure_streak
    assert not r._missing_numbers_by_source and not r._unlisted_numbers_by_source
    m = r.public_status()['seat_refresh_throughput']['inventory_retry_lane']
    assert m['restored_retry_deadlines_on_startup'] == 1 and m['active_checkpoint_deadlines'] == 1
    assert r._next_ready_routine((url,), '_preferred_cursor', time.time()) is None
    r._manual_queue.append(url)
    assert r._next_source(0) == url
    assert r._next_ready_routine((urls[0],), '_preferred_cursor', time.time()) == urls[0]


def test_expired_deadline_not_restored(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    deadline = fail(s, urls[2]); write_checkpoint(s)
    monkeypatch.setattr(time, 'time', lambda: deadline + 1)
    r, _ = fixture(tmp_path, monkeypatch)
    assert urls[2] not in r._source_retry_after
    assert r._retry_checkpoint_restored == 0


def test_graceful_repeated_restart_never_extends_deadline(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    deadline = fail(s, urls[2]); write_checkpoint(s)
    r, _ = fixture(tmp_path, monkeypatch)
    fail(r, urls[0]); write_checkpoint(r)
    again, _ = fixture(tmp_path, monkeypatch)
    assert again._source_retry_after[urls[2]] == deadline
    assert again._retry_checkpoint_restored == 2


def test_changed_inventory_rejects_same_url_checkpoint(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    fail(s, urls[2]); write_checkpoint(s)
    sections = tuple(row.model_copy(update={'schedule_number': '99999'}) if row.source_url == urls[2] else row
                     for row in s.repository.sections)
    r = SeatRefreshService(CourseRepository(sections), cache_path=s.cache_path,
        instructor_cache_path=s.instructor_cache_path, preferred_term='Spring 2027', request_delay_seconds=0)
    assert urls[2] in r._sources
    assert urls[2] not in r._source_retry_after
    assert r._retry_checkpoint_restored == 0


def test_verified_success_clears_checkpoint(tmp_path, monkeypatch):
    s = _service(tmp_path)
    fail(s, URL); write_checkpoint(s)
    _mock_parser(monkeypatch)
    s._refresh_source(FakeClient(), URL)
    assert URL in s._source_last_success
    assert write_checkpoint(s)['deadlines'] == {}
    assert URL not in _service(tmp_path)._source_retry_after


def test_newer_cached_success_invalidates_old_checkpoint(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    url = urls[2]; deadline = fail(s, url); write_checkpoint(s)
    stale_sidecar = s._retry_checkpoint_path.read_bytes()
    s._source_last_success[url] = time.time() + 1
    s._dirty = True
    write_checkpoint(s)
    s._retry_checkpoint_path.write_bytes(stale_sidecar)
    r, _ = fixture(tmp_path, monkeypatch)
    assert url in r._source_last_success and url not in r._source_retry_after


def test_noninventory_failure_does_not_persist_or_retain_old_checkpoint(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    fail(s, urls[2]); write_checkpoint(s)
    s._record_source_failure(urls[2], s._sources[urls[2]], ValueError('ordinary error'), duration_seconds=1)
    assert write_checkpoint(s)['deadlines'] == {}
    r, _ = fixture(tmp_path, monkeypatch)
    assert urls[2] not in r._source_retry_after


@pytest.mark.parametrize('case', ['corrupt','future','too_long','boolean','wrong_schema'])
def test_invalid_checkpoint_fails_open(tmp_path, monkeypatch, case):
    s, urls = fixture(tmp_path, monkeypatch)
    url = urls[2]; fail(s, url); payload = write_checkpoint(s)
    row = next(iter(payload['deadlines'].values()))
    if case == 'future': row['failed_at'] = time.time() + 60
    elif case == 'too_long': row['retry_after'] = row['failed_at'] + 21601
    elif case == 'boolean': row['failed_at'] = True
    elif case == 'wrong_schema': payload['schema_version'] = 999
    s._retry_checkpoint_path.write_text('bad json' if case == 'corrupt' else json.dumps(payload), encoding='utf-8')
    r, _ = fixture(tmp_path, monkeypatch)
    assert url not in r._source_retry_after
    assert r._retry_checkpoint_restored == 0
