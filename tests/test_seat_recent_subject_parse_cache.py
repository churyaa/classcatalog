"""Offline integration tests on the real seat scheduler; no network calls."""
import time
from unittest.mock import Mock

import pytest

from test_seat_proven_batch import HIST, make_service, snapshot
from test_seat_empty_precheck import CONTEXT, URL, prepared


def metrics(service):
    return service.public_status()['seat_refresh_throughput']['recent_subject_parse_cache']


def test_repeated_batch_proof_parses_once(tmp_path):
    service, urls, _ = make_service(tmp_path)
    client, pages, result = snapshot(service, urls, ['HIST 112'])
    client.parse_subject_pages = Mock(return_value=result)
    with service._lock:
        for _ in range(4):
            search = service._recent_batch_search_locked(HIST)
            assert search == (pages, result)
            assert service._batch_offering_proven_locked(search, HIST, urls['HIST 112'])
    assert client.parse_subject_pages.call_count == 1
    assert metrics(service)['parse_attempts_last_300s'] == 1
    assert metrics(service)['cache_hits_last_300s'] == 3
    assert not service._records and not service._source_last_success


@pytest.mark.parametrize('mode,reason', [('missing','recent_subject_offering_not_unique_or_missing'), ('ambiguous','recent_subject_offering_not_unique_or_missing'), ('capped','recent_subject_capped'), ('unique',None), ('wrong_term',None), ('incomplete',None)])
def test_batch_and_precheck_share_parse(tmp_path, monkeypatch, mode, reason):
    service, client = prepared(tmp_path, monkeypatch, mode)
    original = client.parse_subject_pages
    client.parse_subject_pages = Mock(side_effect=original)
    with service._lock:
        service._recent_batch_search_locked(CONTEXT)
    assert service._recent_empty_grid_precheck(client, URL, service._sources[URL]) == reason
    assert client.parse_subject_pages.call_count == 1
    assert metrics(service)['cache_hits_last_300s'] == 1
    assert not service._source_last_success and not service.missing_section_keys()


@pytest.mark.parametrize('guard', ['manual','viewed','saved','generation','age','affinity','source','client'])
def test_cached_negative_does_not_bypass_guard(tmp_path, monkeypatch, guard):
    service, client = prepared(tmp_path, monkeypatch)
    source = service._sources[URL]
    assert service._recent_empty_grid_precheck(client, URL, source) == 'recent_subject_offering_not_unique_or_missing'
    if guard == 'manual': service._next_selected_was_manual = True
    elif guard == 'viewed': service._interests[URL] = time.time()+600
    elif guard == 'saved': service._saved_interests[URL] = time.time()+600
    elif guard == 'generation': client.public_session_generation += 1
    elif guard == 'age':
        owner, context, gen, stamp, pages = service._recent_fresh_subject
        service._recent_fresh_subject = owner, context, gen, stamp-61, pages
    elif guard == 'affinity': service._worker_context_affinity = None
    elif guard == 'source': service._reuse_exact_source_urls.discard(URL)
    elif guard == 'client': client = object()
    assert service._recent_empty_grid_precheck(client, URL, source) is None
    assert metrics(service)['cache_hits_last_300s'] == 0


def test_fresh_context_clears_cache(tmp_path, monkeypatch):
    service, client = prepared(tmp_path, monkeypatch)
    with service._lock:
        assert service._recent_batch_search_locked(CONTEXT) is not None
    assert service._recent_subject_parse_cache is not None
    service._prepare_worker_subject(client, CONTEXT, service._sources[URL], can_reuse=False)
    assert service._recent_subject_parse_cache is None
    with service._lock:
        assert service._recent_batch_search_locked(CONTEXT) is not None
    assert metrics(service)['parse_attempts_last_300s'] == 2
    assert metrics(service)['cache_hits_last_300s'] == 0
