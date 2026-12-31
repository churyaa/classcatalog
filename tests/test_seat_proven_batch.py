"""Offline scheduler tests; no SDSU requests and no production files."""
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import pytest

from test_seat_context_followup import HIST, make_service, mark_verified_success


def snapshot(service, urls, proven):
    hits = []
    for name in proven:
        url = urls[name]
        source = service._sources[url]
        service._reuse_exact_source_urls.add(url)
        detail = urlparse(source.recovery_detail_url)
        params = parse_qs(detail.query)
        params['STRM'] = [HIST[1]]
        detail_url = urlunparse(detail._replace(query=urlencode(params, doseq=True)))
        hits.append(SimpleNamespace(course_code=name, term=HIST[0], term_code=HIST[1], subject=HIST[2],
                    crse_id=params['CRSE_ID'][0], crse_offer_nbr=params['CRSE_OFFER_NBR'][0],
                    acad_career=params['ACAD_CAREER'][0], detail_url=detail_url, section_count=1))
    pages = SimpleNamespace(term=HIST[0], term_code=HIST[1], subject=HIST[2], exact_facet_applied=True, verified_absent=False)
    result = SimpleNamespace(term=HIST[0], term_code=HIST[1], subject=HIST[2], complete=True, courses=hits)
    client = SimpleNamespace(public_session_generation=1, parse_subject_pages=lambda p: result)
    service._recent_fresh_subject = (client, HIST, 1, time.monotonic(), pages)
    service._worker_context_affinity = HIST
    return client, pages, result


def metric(service):
    return service.public_status()['seat_refresh_throughput']['context_batch_selection']


def test_viewed_followup_prefers_proven_sibling(tmp_path):
    s, urls, nums = make_service(tmp_path)
    s.register_interest((nums['HIST 110'], nums['BIOL 350']))
    assert s._next_source(0) == urls['HIST 110']
    mark_verified_success(s, urls['HIST 110'])
    snapshot(s, urls, ['HIST 112'])
    assert s._next_source(1) == urls['HIST 112']
    assert metric(s)['proven_reorders_last_300s'] == 1
    assert urls['HIST 111'] not in s._source_retry_after


@pytest.mark.parametrize('guard', ['generation','expired','incomplete','wrong_term','duplicate','no_sections','cooling','recent','fresh','older_tier','age_gap','no_facet'])
def test_no_unsafe_preference(tmp_path, guard):
    s, urls, _ = make_service(tmp_path)
    mark_verified_success(s, urls['HIST 110'])
    c,p,r = snapshot(s, urls, ['HIST 112'])
    now = time.time()
    if guard == 'generation': c.public_session_generation += 1
    elif guard == 'expired': s._recent_fresh_subject = (c,HIST,1,time.monotonic()-61,p)
    elif guard == 'incomplete': r.complete = False
    elif guard == 'wrong_term': r.courses[0].detail_url = r.courses[0].detail_url.replace('STRM=2273','STRM=2275')
    elif guard == 'duplicate': r.courses *= 2
    elif guard == 'no_sections': r.courses[0].section_count = 0
    elif guard == 'cooling': s._source_retry_after[urls['HIST 112']] = now+1800
    elif guard == 'recent': s._source_last_attempt[urls['HIST 112']] = now
    elif guard == 'fresh': s._source_last_success[urls['HIST 112']] = now
    elif guard == 'older_tier': s._source_last_success[urls['HIST 112']] = now-7200
    elif guard == 'age_gap': s._source_last_attempt[urls['HIST 112']] = now-1000
    elif guard == 'no_facet': p.exact_facet_applied = False
    assert s._choose_context_followup_locked(HIST, now) == urls['HIST 111']
    assert metric(s)['proven_reorders_last_300s'] == 0


def routine(tmp_path):
    s, urls, nums = make_service(tmp_path)
    assert s._next_source(0) == urls['HIST 110']
    mark_verified_success(s, urls['HIST 110'])
    snapshot(s, urls, ['HIST 111','HIST 112'])
    assert s._next_source(1) == urls['HIST 111']
    assert metric(s)['extra_followups_armed_last_300s'] == 1
    return s, urls, nums


def test_extra_is_bounded_and_requires_success(tmp_path):
    s, urls, _ = routine(tmp_path)
    mark_verified_success(s, urls['HIST 111'])
    assert s._next_source(2) == urls['HIST 112']
    assert metric(s)['extra_followups_selected_last_300s'] == 1
    assert s._routine_followup_after is None
    assert s._routine_batch_count == 3


@pytest.mark.parametrize('guard', ['manual','viewed','saved','fifth','failed','generation','cap'])
def test_extra_preserves_priority_and_guard(tmp_path, guard):
    s, urls, nums = routine(tmp_path)
    if guard != 'failed': mark_verified_success(s, urls['HIST 111'])
    if guard == 'manual': s._manual_queue.append(urls['MATH 150'])
    elif guard == 'viewed': s.register_interest((nums['BIOL 350'],))
    elif guard == 'saved': s._saved_interests[urls['BIOL 350']] = time.time()+600
    elif guard == 'fifth': s._routine_turn = 4
    elif guard == 'generation': s._recent_fresh_subject[0].public_session_generation += 1
    elif guard == 'cap': s._routine_batch_count = 3
    chosen = s._next_source(2)
    if guard in ('manual','fifth'): assert chosen == urls['MATH 150']
    if guard in ('viewed','saved'): assert chosen == urls['BIOL 350']
    assert metric(s)['extra_followups_selected_last_300s'] == 0


def test_extra_cannot_bypass_never_successful_other_subject(tmp_path):
    s, urls, _ = routine(tmp_path)
    mark_verified_success(s, urls['HIST 111'])
    # HIST 112 is stale but BIOL 350 has never been successfully refreshed.
    s._source_last_success[urls['HIST 112']] = time.time()-7200
    assert s._next_source(2) == urls['BIOL 350']
    assert metric(s)['extra_followups_selected_last_300s'] == 0
