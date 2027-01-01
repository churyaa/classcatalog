"""Repository integration regressions; no network calls."""
from dataclasses import replace
from types import SimpleNamespace
import time

import pytest
from classcatalog.seats import SeatUnverifiedEmptyGridError
from test_seat_empty_recovery import (
    FakeClient, URL, DETAIL_URL, NEW_URL, NUMBERS, _service, _mock_parser, _parsed,
)

IDENTITY = '&STRM=2273&ACAD_CAREER=UGRD'
WRAPPER = DETAIL_URL + IDENTITY
INFO = NEW_URL + '&CRSE_ID=037075&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD'

class NarrowClient(FakeClient):
    public_session_generation = 1

    def __init__(self, mode='ok'):
        self.mode = mode
        super().__init__(hits=[self.hit(detail_url=WRAPPER)])
        self.calls = []

    def rehydrate_subject_context(self, **kwargs):
        self.calls.append(kwargs)
        self.searches += 1
        self.public_session_generation += 1
        return SimpleNamespace(term='Spring 2027', term_code='2273', subject='HIST',
                               verified_absent=False, exact_facet_applied=True)

    def parse_subject_pages(self, pages):
        result = super().parse_subject_pages(pages)
        result.filtered_result_cap_warning = False
        if self.mode == 'missing': result.courses = []
        elif self.mode == 'duplicate': result.courses *= 2
        elif self.mode == 'wrong_term': result.courses[0].detail_url = WRAPPER.replace('2273','2275')
        elif self.mode == 'wrong_career': result.courses[0].detail_url = WRAPPER.replace('UGRD','GRAD')
        elif self.mode == 'capped': result.filtered_result_cap_warning = True; result.complete = False
        elif self.mode == 'missing_career': result.courses[0].acad_career = None
        return result

    def fetch_detail_pages(self, url):
        detail = super().fetch_detail_pages(url)
        detail.course_info_url = INFO
        if self.mode == 'wrong_grid_url': detail.course_info_url = INFO.replace('2273','2275')
        if self.mode == 'reset': self.public_session_generation += 1
        return detail


def prepared(tmp_path, monkeypatch, mode='ok', precheck='recent_subject_capped', recovered=None):
    service = _service(tmp_path)
    _mock_parser(monkeypatch, recovered=recovered)
    source = replace(service._sources[URL], url=INFO, recovery_detail_url=WRAPPER)
    service._sources[INFO] = source
    service._source_term_names[INFO] = ('Spring 2027',)
    service._reuse_exact_source_urls.add(INFO)
    monkeypatch.setattr(service, '_recent_empty_grid_precheck', lambda *_: precheck)
    return service, source, NarrowClient(mode)


def test_narrow_verified(tmp_path, monkeypatch):
    s, source, c = prepared(tmp_path, monkeypatch)
    _, parsed = s._recover_explicit_empty_grid(c, INFO, source)
    assert {o.class_number for o in parsed.options} == set(NUMBERS)
    assert c.calls == [dict(term='Spring 2027', term_code='2273', subject='HIST', course_search_text='HIST 110', mark_success=False)]
    assert c.details == 1 and c.last_detail_url == WRAPPER
    assert s._resolved_url_by_source[INFO] == INFO
    assert INFO not in s._source_last_success  # recovery alone is not a seat write
    assert s._worker_context_affinity is None
    assert s._narrow_empty_status_locked()['grid_verified_last_300s'] == 1


@pytest.mark.parametrize('mode,details', [('missing',0),('duplicate',0),('wrong_term',0),('wrong_career',0),('missing_career',0),('capped',0),('wrong_grid_url',1),('reset',1)])
def test_narrow_fail_closed(tmp_path, monkeypatch, mode, details):
    s, source, c = prepared(tmp_path, monkeypatch, mode)
    with pytest.raises(SeatUnverifiedEmptyGridError):
        s._recover_explicit_empty_grid(c, INFO, source)
    assert c.searches == 1 and c.details == details
    assert INFO not in s._resolved_url_by_source and INFO not in s._source_last_success
    assert not s.missing_section_keys()
    assert s._narrow_empty_status_locked()['unverified_last_300s'] == 1


@pytest.mark.parametrize('numbers', [NUMBERS[:-1], (*NUMBERS,'55555'), ('55555',)])
def test_inventory_differences_are_not_removal_evidence(tmp_path, monkeypatch, numbers):
    s, source, c = prepared(tmp_path, monkeypatch, recovered=_parsed(numbers=numbers))
    with pytest.raises(SeatUnverifiedEmptyGridError):
        s._recover_explicit_empty_grid(c, INFO, source)
    assert c.details == 1 and INFO not in s._resolved_url_by_source
    assert not s.missing_section_keys()


def test_global_limit_and_missing_precheck(tmp_path, monkeypatch):
    s, source, c = prepared(tmp_path, monkeypatch, precheck='recent_subject_offering_not_unique_or_missing')
    before = s._last_empty_recovery_attempt_monotonic
    with pytest.raises(SeatUnverifiedEmptyGridError, match='recent_subject_offering_not_unique_or_missing'):
        s._recover_explicit_empty_grid(c, INFO, source)
    assert c.searches == 0 and s._last_empty_recovery_attempt_monotonic == before
    s._last_empty_recovery_attempt_monotonic = time.monotonic()
    with pytest.raises(SeatUnverifiedEmptyGridError, match='global_rate_limit'):
        s._recover_explicit_empty_grid(c, INFO, source)
    assert c.searches == 0


def test_invalid_source_preserves_capped_precheck(tmp_path, monkeypatch):
    s, source, c = prepared(tmp_path, monkeypatch)
    s._reuse_exact_source_urls.discard(INFO)
    before = s._last_empty_recovery_attempt_monotonic
    with pytest.raises(SeatUnverifiedEmptyGridError, match='recent_subject_capped'):
        s._recover_explicit_empty_grid(c, INFO, source)
    assert c.searches == 0 and s._last_empty_recovery_attempt_monotonic == before


def test_narrow_budget_preserved(tmp_path, monkeypatch):
    s, source, c = prepared(tmp_path, monkeypatch)
    with pytest.raises(SeatUnverifiedEmptyGridError, match='recovery_budget_exceeded'):
        s._recover_explicit_empty_grid(c, INFO, source, refresh_started_monotonic=time.monotonic()-100)
    assert c.searches == 0 and c.details == 0
    assert s._narrow_empty_status_locked()['attempt_last_300s'] == 0


@pytest.mark.parametrize('narrow', [False, True])
def test_session_rehydrate_keyword_and_reset(narrow):
    from classcatalog.scraping.session import SdsuPeopleSoftSession
    calls = []
    marker = object()
    def fetch(**kwargs):
        calls.append(kwargs)
        return marker
    client = SimpleNamespace(config=SimpleNamespace(in_run_state_recovery_attempts=0),
                             reset_public_session=lambda: calls.append('reset'),
                             fetch_subject_pages=fetch,
                             record_state_success=lambda: calls.append('success'))
    extra = dict(course_search_text='ART 627', mark_success=False) if narrow else {}
    result = SdsuPeopleSoftSession.rehydrate_subject_context(client, term='Spring 2027', term_code='2273', subject='ART', **extra)
    expected = dict(term='Spring 2027', term_code='2273', subject='ART')
    if narrow: expected.update(_search_text='ART 627', _allow_aliases=False)
    assert result is marker
    assert calls == ['reset', expected] + ([] if narrow else ['success'])
