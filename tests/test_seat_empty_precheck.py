"""Offline regression cases for negative-only duplicate recovery deferral."""
import time
from types import SimpleNamespace

import pytest

from test_seat_empty_recovery import (
    FakeClient, URL, DETAIL_URL, NUMBERS, _service, _mock_parser,
)

CONTEXT = ('Spring 2027', '2273', 'HIST')


class PreparedClient(FakeClient):
    public_session_generation = 1

    def __init__(self, *, mode='missing'):
        self.mode = mode
        super().__init__(hits=[self.hit(detail_url=DETAIL_URL + '&STRM=2273')])

    def rehydrate_subject_context(self, *, term, term_code, subject):
        self.searches += 1
        self.public_session_generation += 1
        return SimpleNamespace(term=term, term_code=term_code, subject=subject,
                               exact_facet_applied=True, verified_absent=False,
                               first=self.searches == 1)

    def parse_subject_pages(self, pages):
        result = super().parse_subject_pages(pages)
        result.filtered_result_cap_warning = False
        if pages.first:
            if self.mode == 'missing':
                result.courses = [self.hit(course_code='HIST 999', detail_url=DETAIL_URL + '&STRM=2273')]
            elif self.mode == 'ambiguous':
                result.courses = result.courses * 2
            elif self.mode in ('capped', 'incomplete'):
                result.complete = False
                result.filtered_result_cap_warning = self.mode == 'capped'
            elif self.mode == 'wrong_term':
                result.courses = [self.hit(course_code='HIST 999', detail_url=DETAIL_URL + '&STRM=2275')]
        return result


def prepared(tmp_path, monkeypatch, mode='missing'):
    service = _service(tmp_path)
    _mock_parser(monkeypatch)
    source = service._sources[URL]
    # The fixture's URL is simplified; explicitly select the exact-source test path.
    service._reuse_exact_source_urls.add(URL)
    client = PreparedClient(mode=mode)
    service._prepare_worker_subject(client, CONTEXT, source, can_reuse=False)
    service._worker_context_affinity = CONTEXT
    return service, client


@pytest.mark.parametrize('mode,reason', [
    ('missing', 'recent_subject_offering_not_unique_or_missing'),
    ('ambiguous', 'recent_subject_offering_not_unique_or_missing'),
    ('capped', 'recent_subject_capped'),
])
def test_negative_precheck_defers_only_optional_search(tmp_path, monkeypatch, mode, reason):
    service, client = prepared(tmp_path, monkeypatch, mode)
    before = service._last_empty_recovery_attempt_monotonic
    service._refresh_source(client, URL)
    assert (client.direct_fetches, client.searches, client.details) == (1, 1, 0)
    assert URL not in service._source_last_success
    assert service.missing_section_keys() == set()
    assert service._last_empty_recovery_attempt_monotonic == before
    assert service._source_retry_after[URL] > time.time()
    metrics = service.public_status()['seat_refresh_throughput']
    assert metrics['empty_grid_recovery_precheck']['deferred_last_300s'] == 1
    assert metrics['seat_failure_cost_last_300s']['categories']['empty_grid:' + reason]['attempts'] == 1
    for section in service.repository.seat_snapshot(NUMBERS).values():
        assert section.seats_available == 10
        assert section.seat_updated_at is None


@pytest.mark.parametrize('guard', ['manual','viewed','saved','generation','age','affinity','source','client'])
def test_guard_preserves_legacy_recovery(tmp_path, monkeypatch, guard):
    service, client = prepared(tmp_path, monkeypatch)
    if guard == 'manual':
        service._next_selected_was_manual = True
    elif guard == 'viewed':
        service._interests[URL] = time.time() + 600
    elif guard == 'saved':
        service._saved_interests[URL] = time.time() + 600
    elif guard == 'generation':
        client.public_session_generation += 1
    elif guard == 'age':
        owner, context, generation, captured, pages = service._recent_fresh_subject
        service._recent_fresh_subject = owner, context, generation, captured - 61, pages
    elif guard == 'affinity':
        service._worker_context_affinity = None
    elif guard == 'source':
        service._reuse_exact_source_urls.discard(URL)
    elif guard == 'client':
        client = PreparedClient(mode='unique')
    prior_searches = client.searches
    service._refresh_source(client, URL)
    assert client.searches == prior_searches + 1
    # A first-search miss can still fail normally; the important guarantee is
    # that the optional legacy search was allowed, not its result.
    assert service.public_status()['seat_refresh_throughput']['empty_grid_recovery_precheck']['deferred_last_300s'] == 0


@pytest.mark.parametrize('mode', ['unique', 'incomplete', 'wrong_term'])
def test_inconclusive_or_recoverable_search_uses_legacy(tmp_path, monkeypatch, mode):
    service, client = prepared(tmp_path, monkeypatch, mode)
    service._refresh_source(client, URL)
    assert client.searches == 2 and client.details == 1
    assert URL in service._source_last_success


def test_global_limit_retained(tmp_path, monkeypatch):
    service, client = prepared(tmp_path, monkeypatch)
    service._last_empty_recovery_attempt_monotonic = time.monotonic()
    service._refresh_source(client, URL)
    assert client.searches == 1 and client.details == 0
    assert service.admin_status()['seat_failures'][0]['empty_recovery_status'] == 'global_rate_limit'
    assert service.public_status()['seat_refresh_throughput']['empty_grid_recovery_precheck']['deferred_last_300s'] == 0
