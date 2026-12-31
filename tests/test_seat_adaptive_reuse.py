"""Offline regression coverage of negative reuse hints and failure cost totals."""
import time
import pytest
from classcatalog.seats import (
    SeatUnverifiedEmptyGridError, SeatInventoryMismatchError,
    SeatRefreshRecoveryDeferredError,
)
from test_seat_subject_session_reuse import FakeClient, fixture, metrics


def throughput(service):
    return service.public_status()['seat_refresh_throughput']


def test_incomplete_reuse_learns_hint_and_preserves_global_guard(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    clock = [10000.0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    fake = FakeClient()
    source = service._sources[urls[2]]
    context = service._seat_source_context(source)
    previous = service._seat_source_context(service._sources[urls[0]])
    other = service._sources[urls[3]]
    other_context = service._seat_source_context(other)
    original = fake.parse_subject_pages
    def incomplete(pages):
        result = original(pages)
        result.complete = False
        return result
    fake.parse_subject_pages = incomplete
    assert not service._prepare_worker_subject(fake, context, source, can_reuse=True)
    assert fake.calls == [('FIN', False), ('FIN', True)]
    assert metrics(service)['last_cooldown_reason'] == 'rejected_search'
    assert throughput(service)['adaptive_subject_reuse']['active_subject_contexts'] == 1
    def allowed(src, target):
        return service._guarded_subject_reuse_allowed(fake, previous, target, src, fake.public_session_generation)
    assert not allowed(other, other_context)
    assert metrics(service)['blocked_last_300s']['cooldown'] == 1
    clock[0] += 900
    assert allowed(other, other_context)
    assert not allowed(source, context)
    assert throughput(service)['adaptive_subject_reuse']['skipped_last_300s'] == 1
    # No extra cooldown is started just by choosing the normal fresh path.
    assert metrics(service)['cooldown_remaining_seconds'] == 0
    assert not service._prepare_worker_subject(fake, context, source, can_reuse=False)
    assert fake.calls[-1] == ('FIN', True)
    clock[0] += 2700
    assert allowed(source, context)
    assert throughput(service)['adaptive_subject_reuse']['active_subject_contexts'] == 0
    fake.parse_subject_pages = original
    assert service._prepare_worker_subject(fake, context, source, can_reuse=True)


def test_hint_is_term_specific_and_guard_still_checks_generation(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    spring = service._seat_source_context(service._sources[urls[2]])
    summer_source = service._sources[urls[4]]
    summer = service._seat_source_context(summer_source)
    service._remember_incomplete_reuse_subject(spring)
    assert service._guarded_subject_reuse_allowed(fake, summer, summer, summer_source, 0)
    assert not service._guarded_subject_reuse_allowed(fake, summer, summer, summer_source, 99)
    assert not service._guarded_subject_reuse_allowed(fake, spring, summer, summer_source, 0)


def test_unrelated_rejection_does_not_create_hint(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient(); fake.wrong_identity = True
    source = service._sources[urls[2]]
    assert not service._prepare_worker_subject(fake, service._seat_source_context(source), source, can_reuse=True)
    assert throughput(service)['adaptive_subject_reuse']['active_subject_contexts'] == 0


def test_failure_cost_records_attempts_without_refreshing_seats(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    clock = [10000.0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    source = service._sources[urls[2]]
    kwargs = dict(course_code='FIN 331', term='Spring 2027', expected_class_numbers={'1267'})
    cases = [
        (SeatUnverifiedEmptyGridError(**kwargs, recovery_status='course_offering_not_unique_or_missing'), 22.0),
        (SeatUnverifiedEmptyGridError(**kwargs, recovery_status='global_rate_limit'), 2.0),
        (SeatInventoryMismatchError(**kwargs, observed_class_numbers={'9999'}), 3.0),
        (SeatUnverifiedEmptyGridError(**kwargs, recovery_status='secret upstream message'), 1.0),
    ]
    before = dict(service._records)
    for exc, seconds in cases:
        service._record_source_failure(urls[2], source, exc, duration_seconds=seconds)
    data = throughput(service)['seat_failure_cost_last_300s']
    assert data['attempts'] == 4 and data['seconds'] == 28.0
    assert data['categories']['empty_grid:course_offering_not_unique_or_missing']['seconds'] == 22.0
    assert data['categories']['empty_grid:global_rate_limit']['seconds'] == 2.0
    assert data['categories']['inventory_mismatch']['seconds'] == 3.0
    assert data['categories']['empty_grid:other']['seconds'] == 1.0
    assert 'secret' not in str(data)
    assert service._records == before
    clock[0] += 301
    assert throughput(service)['seat_failure_cost_last_300s']['attempts'] == 0
