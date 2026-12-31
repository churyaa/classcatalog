"""Offline integration regressions for the bounded inventory retry lane."""
import time
from collections import deque

import pytest

from classcatalog.seats import SeatInventoryMismatchError, SeatUnverifiedEmptyGridError
from test_seat_context_followup import make_service, HIST
from test_seat_empty_recovery import _service, _mock_parser, FakeClient, URL, NUMBERS


def test_mixed_lane_four_ordinary_then_review(tmp_path):
    service, urls, _ = make_service(tmp_path)
    bad = urls['HIST 110']
    service._inventory_retry_sources.add(bad)
    now = time.time()
    pool = service._preferred_sources
    for url in pool:
        if url != bad:
            service._source_last_success[url] = now - 7200
    picks = [service._next_ready_routine(pool, '_preferred_cursor', now) for _ in range(10)]
    assert [i for i, url in enumerate(picks) if url == bad] == [4, 9]
    summary = service.public_status()['seat_refresh_throughput']['inventory_retry_lane']
    assert summary['review_selections_last_300s'] == 2
    assert summary['ordinary_mixed_selections_last_300s'] == 8


def test_review_lane_does_not_override_cooldown(tmp_path):
    service, urls, _ = make_service(tmp_path)
    bad = urls['HIST 110']
    now = time.time()
    service._inventory_retry_sources.add(bad)
    service._inventory_retry_turns[('_preferred_cursor', None)] = 4
    service._source_retry_after[bad] = now + 100
    assert service._next_ready_routine(service._preferred_sources, '_preferred_cursor', now) != bad
    assert service._inventory_retry_turns[('_preferred_cursor', None)] == 4
    assert service._next_ready_routine(service._preferred_sources, '_preferred_cursor', now + 101) == bad


def test_fallback_when_no_ordinary_eligible(tmp_path):
    service, urls, _ = make_service(tmp_path)
    bad = urls['HIST 110']
    now = time.time()
    service._inventory_retry_sources.add(bad)
    for url in service._preferred_sources:
        if url != bad:
            service._source_retry_after[url] = now + 100
    assert service._next_ready_routine(service._preferred_sources, '_preferred_cursor', now) == bad
    service._source_retry_after[bad] = now + 100
    assert service._next_ready_routine(service._preferred_sources, '_preferred_cursor', now) is None


def test_review_lane_is_pool_specific(tmp_path):
    service, urls, _ = make_service(tmp_path)
    bad = urls['HIST 110']
    service._inventory_retry_sources.add(bad)
    now = time.time()
    for _ in range(4):
        assert service._next_ready_routine(service._preferred_sources, '_preferred_cursor', now) != bad
    assert service._inventory_retry_lane_locked(service._preferred_sources, '_preferred_cursor', now, None) is True
    assert service._inventory_retry_lane_locked(service._preferred_sources, '_other_cursor', now, 'Fall 2026') is False


def test_manual_and_viewed_bypass_review_lane(tmp_path):
    service, urls, nums = make_service(tmp_path)
    bad = urls['HIST 110']
    service._inventory_retry_sources.add(bad)
    service._manual_queue.append(bad)
    service._source_retry_after[bad] = time.time() + 600
    assert service._next_source(0) == bad
    service._source_retry_after.pop(bad)
    service.register_interest((nums['HIST 110'],))
    assert service._next_source(1) == bad


def test_known_review_source_not_selected_as_bonus_sibling(tmp_path):
    service, urls, _ = make_service(tmp_path)
    bad = urls['HIST 111']
    service._inventory_retry_sources.add(bad)
    service._source_last_success[urls['HIST 110']] = time.time()
    assert service._choose_context_followup_locked(HIST, time.time()) == urls['HIST 112']
    service._inventory_retry_sources.add(urls['HIST 112'])
    assert service._choose_context_followup_locked(HIST, time.time()) is None


@pytest.mark.parametrize('kind', ['empty', 'mismatch'])
def test_real_failure_tracks_review_and_verified_course_success_clears_it(tmp_path, monkeypatch, kind):
    service = _service(tmp_path)
    source = service._sources[URL]
    expected = set(NUMBERS)
    if kind == 'empty':
        exc = SeatUnverifiedEmptyGridError(course_code='HIST 110', term='Spring 2027',
            expected_class_numbers=expected, recovery_status='course_offering_not_unique_or_missing')
    else:
        exc = SeatInventoryMismatchError(course_code='HIST 110', term='Spring 2027',
            expected_class_numbers=expected, observed_class_numbers={'99999'})
    service._record_source_failure(URL, source, exc, duration_seconds=2.0)
    assert URL in service._inventory_retry_sources
    assert service._source_retry_after[URL] > time.time()
    assert URL not in service._source_last_success
    _mock_parser(monkeypatch)
    service._refresh_source(FakeClient(), URL)
    assert URL in service._source_last_success
    assert URL not in service._inventory_retry_sources


def test_cache_seed_only_full_disjoint_inventory_evidence(tmp_path):
    service = _service(tmp_path)
    source = service._sources[URL]
    exc = SeatInventoryMismatchError(course_code='HIST 110', term='Spring 2027',
        expected_class_numbers=set(NUMBERS), observed_class_numbers={'99999'})
    service._record_source_failure(URL, source, exc, duration_seconds=2.0)
    service._flush_cache(force=True)
    restored = _service(tmp_path)
    assert URL in restored._inventory_retry_sources
    assert URL not in restored._source_last_success
    # Unverified empty responses clear the old inventory evidence, not seats.
    exc2 = SeatUnverifiedEmptyGridError(course_code='HIST 110', term='Spring 2027',
        expected_class_numbers=set(NUMBERS), recovery_status='course_offering_not_unique_or_missing')
    restored._record_source_failure(URL, restored._sources[URL], exc2, duration_seconds=2.0)
    restored._flush_cache(force=True)
    assert URL not in _service(tmp_path)._inventory_retry_sources


def test_noninventory_failure_does_not_create_review_lane(tmp_path):
    service = _service(tmp_path)
    service._record_source_failure(URL, service._sources[URL], ValueError('ordinary transient'), duration_seconds=1)
    assert URL not in service._inventory_retry_sources
