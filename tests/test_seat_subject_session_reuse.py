"""Offline regression tests: verified session reuse never trusts wrong subject data."""
from __future__ import annotations

from types import SimpleNamespace
import time

from classcatalog.repository import CourseRepository, SAMPLE_DATA_PATH
from classcatalog.seats import SeatRefreshService
from classcatalog.scraping.session import SdsuPeopleSoftSession, SdsuHttpConfig

BASE = (
    "https://cmsweb.cms.sdsu.edu/psc/CSDPRD/EMPLOYEE/SA/c/"
    "SSR_STUDENT_FL.SSR_CRSE_INFO_FL.GBL?Page=SSR_CRSE_INFO_FL"
)


def fixture(tmp_path, monkeypatch, *, enabled=True):
    monkeypatch.setenv("CLASSCATALOG_SEAT_REUSE_SUBJECT_SESSION", "1" if enabled else "0")
    model = CourseRepository.from_json(
        SAMPLE_DATA_PATH, catalog_path=None, ratings_path=None,
    ).sections[0]
    specs = [
        ("HIST 110", "HIST", "Spring 2027", "2273", "11310", "037075"),
        ("HIST 111", "HIST", "Spring 2027", "2273", "11311", "037076"),
        ("FIN 331", "FIN", "Spring 2027", "2273", "1267", "035728"),
        ("BIOL 350", "BIOL", "Spring 2027", "2273", "1871", "034111"),
        ("FIN 331", "FIN", "Summer 2027", "2275", "1267", "035728"),
    ]
    sections = []
    urls = []
    for i, (code, subject, term, strm, number, crse) in enumerate(specs):
        url = f"{BASE}&STRM={strm}&SYNTH={i}"
        urls.append(url)
        sections.append(model.model_copy(update={
            "id": f"reuse-fixture-{i}", "source_url": url, "term": term,
            "term_code": strm, "subject": subject, "course_code": code,
            "catalog_number": code.split()[-1], "schedule_number": number,
            "section_number": "01", "crse_id": crse, "crse_offer_nbr": "1",
            "acad_career": "UGRD",
        }))
    service = SeatRefreshService(
        CourseRepository(tuple(sections)),
        cache_path=tmp_path / "seats.json",
        instructor_cache_path=tmp_path / "instructors.json",
        preferred_term="Spring 2027", request_delay_seconds=0,
    )
    return service, urls


class FakeClient:
    def __init__(self):
        self.public_session_generation = 0
        self.calls = []
        self.active_context = None
        self.fail_reuse = False
        self.wrong_identity = False
        self.internal_reset = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def bootstrap(self):
        pass

    def rehydrate_subject_context(self, *, term, term_code, subject, reset_session=True):
        self.calls.append((subject, reset_session))
        if not reset_session and self.fail_reuse:
            raise ValueError("stale Fluid subject state")
        if reset_session or (self.internal_reset and not reset_session):
            self.public_session_generation += 1
        self.active_context = (term, term_code, subject)
        return SimpleNamespace(term=term, term_code=term_code, subject=subject, verified_absent=False)

    def parse_subject_pages(self, pages):
        crse = {
            "HIST": ("HIST 110", "037075"),
            "FIN": ("FIN 331", "035728"),
            "BIOL": ("BIOL 350", "034111"),
        }[pages.subject]
        return SimpleNamespace(
            term=pages.term, term_code=pages.term_code, subject=pages.subject,
            complete=True,
            courses=(SimpleNamespace(
                term=pages.term, term_code=pages.term_code, subject=pages.subject,
                course_code=crse[0],
                crse_id="WRONG" if self.wrong_identity else crse[1],
                crse_offer_nbr="1",
                detail_url=(f"{BASE}&STRM={pages.term_code}&CRSE_ID={crse[1]}"
                            "&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD"),
            ),),
        )


def run_worker(service, urls, fake, monkeypatch, *, failures=()):
    queue = list(urls)
    def next_source(_iteration):
        if queue:
            return queue.pop(0)
        service._stop.set()
        return None
    def refresh(_client, source_url):
        if source_url in failures:
            service._failed_sources += 1
            service._worker_context_affinity = None
        else:
            service._successful_sources += 1
            service._source_last_success[source_url] = time.time()
    monkeypatch.setattr(service, "_next_source", next_source)
    monkeypatch.setattr(service, "_refresh_source", refresh)
    service._session_factory = lambda: fake
    service._run()


def metrics(service):
    return service.public_status()["seat_refresh_throughput"]["subject_session_reuse"]


def test_reuse_is_off_by_default_and_reports_flag(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch, enabled=False)
    fake = FakeClient()
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", True)]
    assert not metrics(service)["enabled"]
    assert metrics(service)["attempts_last_300s"] == 0


def test_verified_previous_page_allows_exact_subject_reuse(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    run_worker(service, [urls[0], urls[1], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False)]
    assert metrics(service)["verified_last_300s"] == 1
    assert metrics(service)["fallbacks_last_300s"] == 0


def test_wrong_course_identity_falls_back_to_fresh_subject(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    fake.wrong_identity = True
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("FIN", True)]
    assert metrics(service)["attempts_last_300s"] == 1
    assert metrics(service)["fallbacks_last_300s"] == 1
    assert metrics(service)["verified_last_300s"] == 0


def test_failed_noreset_search_falls_back_to_fresh_subject(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    fake.fail_reuse = True
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("FIN", True)]
    assert metrics(service)["fallbacks_last_300s"] == 1


def test_internal_session_reset_not_counted_as_reuse(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    fake.internal_reset = True
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False)]
    assert metrics(service)["internal_resets_last_300s"] == 1
    assert metrics(service)["verified_last_300s"] == 0


def test_unverified_previous_page_cannot_enable_reuse(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    run_worker(service, [urls[0], urls[2], urls[3]], fake, monkeypatch, failures={urls[0]})
    assert fake.calls[0:2] == [("HIST", True), ("FIN", True)]
    assert metrics(service)["attempts_last_300s"] == 1  # FIN -> BIOL only


def test_public_session_generation_counts_resets():
    class Cookies:
        def clear(self):
            pass
    class Http:
        def __init__(self):
            self.headers = {}
            self.cookies = Cookies()
        def mount(self, *_):
            pass
    http = Http()
    client = SdsuPeopleSoftSession(
        SdsuHttpConfig(delay_seconds=0), http_session=http,
    )
    assert client.public_session_generation == 0
    client.reset_public_session()
    client.reset_public_session()
    assert client.public_session_generation == 2


# Guarded production canary: existing fake client; no SDSU requests.
def test_guard_refuses_cross_semester_even_with_same_course_number(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    run_worker(service, [urls[2], urls[4]], fake, monkeypatch)
    assert fake.calls == [("FIN", True), ("FIN", True)]
    assert metrics(service)["blocked_last_300s"]["term"] == 1
    assert metrics(service)["attempts_last_300s"] == 0


def test_guard_limits_consecutive_reuse(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    run_worker(service, [urls[0], urls[2], urls[3], urls[0], urls[2], urls[3]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("BIOL", False),
                          ("HIST", False), ("FIN", True), ("BIOL", False)]
    assert metrics(service)["blocked_last_300s"]["limit"] == 1
    assert metrics(service)["verified_last_300s"] == 4


def test_guard_rejection_cools_down_other_subjects(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    fake.wrong_identity = True
    run_worker(service, [urls[0], urls[2], urls[3]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("FIN", True), ("BIOL", True)]
    status = metrics(service)
    assert status["cooldowns_last_300s"] == 1
    assert status["blocked_last_300s"]["cooldown"] == 1
    assert 0 < status["cooldown_remaining_seconds"] <= 900


def test_guard_internal_reset_starts_cooldown(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    fake.internal_reset = True
    run_worker(service, [urls[0], urls[2], urls[3]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("BIOL", True)]
    assert metrics(service)["internal_resets_last_300s"] == 1
    assert metrics(service)["last_cooldown_reason"] == "internal_reset"


def test_guard_unverified_page_after_reuse_cools_down(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    run_worker(service, [urls[0], urls[2], urls[3], urls[0]], fake, monkeypatch, failures={urls[2]})
    assert fake.calls == [("HIST", True), ("FIN", False), ("BIOL", True), ("HIST", True)]
    assert metrics(service)["last_cooldown_reason"] == "page_not_verified"
    assert metrics(service)["blocked_last_300s"]["cooldown"] == 1


def test_guard_transient_does_not_add_fresh_reset(tmp_path, monkeypatch):
    import pytest
    from classcatalog.scraping.session import PeopleSoftTransientError
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    def transient(**kwargs):
        fake.calls.append((kwargs["subject"], kwargs["reset_session"]))
        raise PeopleSoftTransientError(method="GET", url=BASE, status_code=429)
    fake.rehydrate_subject_context = transient
    source = service._sources[urls[2]]
    with pytest.raises(PeopleSoftTransientError):
        service._prepare_worker_subject(fake, service._seat_source_context(source), source, can_reuse=True)
    assert fake.calls == [("FIN", False)]
    assert metrics(service)["last_cooldown_reason"] == "upstream_transient"
    assert metrics(service)["fallbacks_last_300s"] == 0


def test_guard_expiry_and_generation(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    source = service._sources[urls[2]]
    target = service._seat_source_context(source)
    previous = service._seat_source_context(service._sources[urls[0]])
    assert not service._guarded_subject_reuse_allowed(fake, previous, target, source, 99)
    assert metrics(service)["blocked_last_300s"]["generation"] == 1
    guard = service._subject_reuse_guard
    guard.reject("test", 100.0)
    assert guard.blocked(999.99, same_term=True, exact_source=True, generation_matches=True) == "cooldown"
    assert guard.blocked(1000.0, same_term=True, exact_source=True, generation_matches=True) is None



def test_guard_wrong_returned_link_term_fails_closed(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    parse = fake.parse_subject_pages
    def wrong_link(pages):
        result = parse(pages)
        result.courses[0].detail_url = result.courses[0].detail_url.replace("STRM=2273", "STRM=2275")
        return result
    fake.parse_subject_pages = wrong_link
    run_worker(service, [urls[0], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("FIN", True)]
    assert metrics(service)["verified_last_300s"] == 0
    assert metrics(service)["fallbacks_last_300s"] == 1


def test_guard_ambiguous_inventory_source_is_not_reused(tmp_path, monkeypatch):
    from dataclasses import replace
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    source = service._sources[urls[2]]
    target = service._seat_source_context(source)
    previous = service._seat_source_context(service._sources[urls[0]])
    mixed = replace(source, schedule_to_term={"1267": "2273", "1268": "2275"})
    assert not service._guarded_subject_reuse_allowed(fake, previous, target, mixed, 0)
    assert metrics(service)["blocked_last_300s"]["source"] == 1
    service._reuse_exact_source_urls.discard(source.url)
    assert not service._guarded_subject_reuse_allowed(fake, previous, target, source, 0)
    assert metrics(service)["blocked_last_300s"]["source"] == 2



def test_guard_unverified_viewed_page_forces_same_subject_reset(tmp_path, monkeypatch):
    service, urls = fixture(tmp_path, monkeypatch)
    fake = FakeClient()
    monkeypatch.setattr(service, "_refresh_viewed_class_fast", lambda _client, url: "unverified" if url == urls[2] else "not_applicable")
    run_worker(service, [urls[0], urls[2], urls[2]], fake, monkeypatch)
    assert fake.calls == [("HIST", True), ("FIN", False), ("FIN", True)]
    assert metrics(service)["last_cooldown_reason"] == "page_not_verified"
