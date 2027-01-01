"""Repository integration tests: no production files and no live upstream calls."""
import time
import pytest
from test_seat_subject_session_reuse import FakeClient, fixture, metrics
from test_seat_proven_batch import routine, metric
from test_seat_context_followup import mark_verified_success


def adaptive(s):
    return s.public_status()['seat_refresh_throughput']['adaptive_subject_reuse']


def test_known_review_uses_fresh_path_without_global_cooldown(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    source = s._sources[urls[2]]
    context = s._seat_source_context(source)
    previous = s._seat_source_context(s._sources[urls[0]])
    other = s._sources[urls[0]]
    generation = fake.public_session_generation
    assert s._guarded_subject_reuse_allowed(fake, previous, context, source, generation)
    before = dict(s._records)
    s._inventory_retry_sources.add(source.url)
    assert not s._guarded_subject_reuse_allowed(fake, previous, context, source, generation)
    assert adaptive(s)['inventory_review_skipped_last_300s'] == 1
    assert metrics(s)['cooldown_remaining_seconds'] == 0
    assert s._records == before and not fake.calls
    assert s._guarded_subject_reuse_allowed(fake, context, previous, other, generation)
    assert not s._prepare_worker_subject(fake, context, source, can_reuse=False)
    assert fake.calls[-1] == (context[2], True)
    # Successful inventory verification elsewhere removes this review flag.
    s._inventory_retry_sources.discard(source.url)
    assert s._guarded_subject_reuse_allowed(fake, previous, context, source, fake.public_session_generation)


def test_global_reuse_guard_takes_precedence(tmp_path, monkeypatch):
    s, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    source = s._sources[urls[2]]
    context = s._seat_source_context(source)
    previous = s._seat_source_context(s._sources[urls[0]])
    s._inventory_retry_sources.add(source.url)
    s._reject_subject_reuse('rejected_search')
    assert not s._guarded_subject_reuse_allowed(fake, previous, context, source, fake.public_session_generation)
    assert adaptive(s)['inventory_review_skipped_last_300s'] == 0
    assert metrics(s)['blocked_last_300s']['cooldown'] == 1
    assert metrics(s)['cooldown_remaining_seconds'] > 0


@pytest.mark.parametrize('guard,reason', [('manual','manual'),('viewed','viewed'),('saved','saved'),
    ('fifth','other_term_reserved'),('failed','root_not_verified'),('generation','no_proven_sibling'),('cap','batch_limit')])
def test_extra_rejection_reason_and_priority(tmp_path, guard, reason):
    s, urls, nums = routine(tmp_path)
    assert metric(s)['extra_followup_pending']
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
    m = metric(s)
    assert m['extra_followups_selected_last_300s'] == 0
    assert m['extra_followup_rejections_last_300s'][reason] == 1
    assert sum(m['extra_followup_rejections_last_300s'].values()) == 1
    assert not m['extra_followup_pending']


def test_global_fairness_reason(tmp_path):
    s, urls, _ = routine(tmp_path)
    mark_verified_success(s, urls['HIST 111'])
    s._source_last_success[urls['HIST 112']] = time.time()-7200
    assert s._next_source(2) == urls['BIOL 350']
    assert metric(s)['extra_followup_rejections_last_300s']['global_fairness'] == 1


def test_verified_extra_is_not_rejection(tmp_path):
    s, urls, _ = routine(tmp_path)
    mark_verified_success(s, urls['HIST 111'])
    assert s._next_source(2) == urls['HIST 112']
    m = metric(s)
    assert m['extra_followups_selected_last_300s'] == 1
    assert not m['extra_followup_pending']
    assert sum(m['extra_followup_rejections_last_300s'].values()) == 0
