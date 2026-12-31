"""Offline integration coverage using the existing guarded-reuse fixture."""
import time
from types import SimpleNamespace

import pytest

from classcatalog.scraping.session import PeopleSoftTransientError
from test_seat_subject_session_reuse import BASE, FakeClient, fixture, run_worker


def summary(service):
    return service.public_status()["seat_refresh_throughput"]["subject_context_diagnostics_last_300s"]


@pytest.mark.parametrize("change,reason", [
    (lambda p, r, h: setattr(p, "verified_absent", True), "verified_absent_subject"),
    (lambda p, r, h: setattr(p, "subject", "WRONG"), "subject_mismatch"),
    (lambda p, r, h: setattr(r, "term_code", "2275"), "requested_term_metadata_mismatch"),
    (lambda p, r, h: setattr(r, "complete", False), "incomplete_subject_result"),
    (lambda p, r, h: setattr(r, "courses", ()), "empty_subject_result"),
    (lambda p, r, h: setattr(h, "course_code", "FIN 999"), "missing_target_course"),
    (lambda p, r, h: setattr(h, "term_code", "2275"), "target_row_metadata_mismatch"),
    (lambda p, r, h: setattr(h, "crse_id", "999999"), "target_course_id_mismatch"),
    (lambda p, r, h: setattr(h, "crse_offer_nbr", "2"), "target_offering_mismatch"),
    (lambda p, r, h: setattr(h, "detail_url", None), "missing_returned_detail_url"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url.replace("&STRM=2273", "")), "missing_independent_term_evidence"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url.replace("STRM=2273", "STRM=2275")), "returned_url_term_mismatch"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url + "&STRM=2273"), "returned_url_term_mismatch"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url.replace("CRSE_ID=035728", "CRSE_ID=999999")), "returned_url_course_id_mismatch"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url.replace("CRSE_OFFER_NBR=1", "CRSE_OFFER_NBR=2")), "returned_url_offering_mismatch"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url.replace("&ACAD_CAREER=UGRD", "")), "missing_returned_career"),
    (lambda p, r, h: setattr(h, "detail_url", h.detail_url.replace("ACAD_CAREER=UGRD", "ACAD_CAREER=GRAD")), "returned_url_career_mismatch"),
])
def test_reasons_fail_closed(tmp_path, monkeypatch, caplog, change, reason):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    source = service._sources[urls[2]]
    context = service._seat_source_context(source)
    parse = fake.parse_subject_pages
    def altered(pages):
        result = parse(pages)
        change(pages, result, result.courses[0])
        assert not service._reuse_search_proves_target(pages, result, context, source)
        return result
    fake.parse_subject_pages = altered
    assert service._prepare_worker_subject(fake, context, source, can_reuse=True) is False
    assert fake.calls == [("FIN", False), ("FIN", True)]
    data = summary(service)
    assert data["reuse_rejection_reasons"] == {reason: 1}
    assert data["last_reuse_rejection_reason"] == reason
    assert data["phases"]["reuse_rejected"]["failures"] == 1
    assert data["phases"]["fallback_fresh"]["successes"] == 1
    assert data["failed_preparations"]["attempts"] == 0
    assert f"reason={reason}" in caplog.text
    assert BASE not in caplog.text


def test_valid_row_after_bad_row_still_verifies(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    parse = fake.parse_subject_pages
    def altered(pages):
        result = parse(pages)
        bad = SimpleNamespace(**vars(result.courses[0]))
        bad.detail_url = None
        result.courses = (bad, *result.courses)
        return result
    fake.parse_subject_pages = altered
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    data = summary(service)
    assert data["phases"]["fresh"]["successes"] == 1
    assert data["phases"]["reuse_verified"]["successes"] == 1
    assert data["reuse_rejection_reasons"] == {}
    assert data["phases"]["fallback_fresh"]["attempts"] == 0
    assert service.admin_status()["seat_refresh_throughput"]["subject_context_diagnostics_last_300s"]["phases"] == data["phases"]


def test_internal_reset_is_context_success_not_reuse(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    fake.internal_reset = True
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    data = summary(service)
    assert data["phases"]["reuse_internal_reset"]["successes"] == 1
    assert data["phases"]["reuse_verified"]["attempts"] == 0
    assert data["reuse_rejection_reasons"] == {"internal_reset": 1}


def test_transient_aborts_without_fallback(tmp_path, monkeypatch, caplog):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    def fail(**kwargs):
        fake.calls.append(kwargs["reset_session"])
        raise PeopleSoftTransientError(method="GET", url=BASE, status_code=429)
    fake.rehydrate_subject_context = fail
    source = service._sources[urls[2]]
    with pytest.raises(PeopleSoftTransientError):
        service._prepare_worker_subject(fake, service._seat_source_context(source), source, can_reuse=True)
    data = summary(service)
    assert fake.calls == [False]
    assert data["phases"]["reuse_aborted"]["failures"] == 1
    assert data["phases"]["fallback_fresh"]["attempts"] == 0
    assert data["failed_preparations"]["failures"] == 1
    assert data["reuse_rejection_reasons"] == {"upstream_transient": 1}
    assert BASE not in caplog.text


@pytest.mark.parametrize("reuse", [False, True])
def test_failed_preparation_rollup(tmp_path, monkeypatch, reuse):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    def fail(**kwargs):
        fake.calls.append(kwargs.get("reset_session", True))
        raise ValueError("private response must not enter new diagnostic")
    fake.rehydrate_subject_context = fail
    source = service._sources[urls[2]]
    with pytest.raises(ValueError):
        service._prepare_worker_subject(fake, service._seat_source_context(source), source, can_reuse=reuse)
    data = summary(service)
    assert fake.calls == ([False, True] if reuse else [True])
    assert data["phases"]["fallback_fresh" if reuse else "fresh"]["failures"] == 1
    assert data["failed_preparations"]["failures"] == 1
    assert data["reuse_rejection_reasons"] == ({"subject_search_error": 1} if reuse else {})


def test_rolling_summary_and_nonoverlapping_phase_math(tmp_path, monkeypatch):
    service, _ = fixture(tmp_path, monkeypatch)
    now = time.monotonic()
    with service._lock:
        service._subject_context_diagnostics.extend([
            (now - 301, "fresh", True, 99.0, ""),
            (now - 10, "fresh", True, 8.0, ""),
            (now - 9, "fresh", False, 2.0, ""),
            (now - 8, "reuse_rejected", False, 3.0, "target_offering_mismatch"),
            (now - 7, "fallback_fresh", False, 5.0, ""),
            (now - 6, "failed_preparation", False, 8.0, ""),
        ])
    data = summary(service)
    assert data["phases"]["fresh"] == {"attempts": 2, "successes": 1, "failures": 1, "seconds": 10.0, "avg_seconds": 5.0, "max_seconds": 8.0}
    assert sum(row["seconds"] for row in data["phases"].values()) == 18.0
    assert data["failed_preparations"]["seconds"] == 8.0
    assert data["phases"]["reuse_verified"]["avg_seconds"] is None
    assert len(service._subject_context_diagnostics) == 5
