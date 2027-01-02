from __future__ import annotations

from bisect import bisect_left, insort
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
from threading import Event, RLock, Thread
from types import SimpleNamespace
import time
from typing import Callable, Mapping, Sequence
from urllib.parse import parse_qs, urlencode, urlparse

from bs4 import BeautifulSoup

from classcatalog.instructors import (
    clean_live_instructor_name,
    load_instructor_cache,
    resolve_instructor_cache_path,
    write_instructor_cache,
)
from classcatalog.models import SeatStatus
from classcatalog.ratings import is_placeholder_instructor
from classcatalog.repository import CourseRepository
from classcatalog.scraping.class_detail import parse_class_information_page
from classcatalog.scraping.class_post import find_class_number_actions
from classcatalog.scraping.constants import DETAIL_URL, INSTITUTION_CODE
from classcatalog.scraping.course_option_pagination import CourseOptionPaginationError
from classcatalog.scraping.parser import ResultParseError, parse_course_info_page
from classcatalog.scraping.session import (
    PeopleSoftCircuitBreakerOpen,
    PeopleSoftSessionError,
    PeopleSoftTransientError,
    SdsuHttpConfig,
    SdsuPeopleSoftSession,
)

SEAT_CACHE_SCHEMA_VERSION = 1
SEAT_REFRESH_ENABLED_ENV = "CLASSCATALOG_SEAT_REFRESH_ENABLED"
SEAT_CACHE_PATH_ENV = "CLASSCATALOG_SEAT_CACHE_PATH"
SEAT_REQUEST_DELAY_ENV = "CLASSCATALOG_SEAT_REQUEST_DELAY_SECONDS"
SEAT_PRIORITY_INTERVAL_ENV = "CLASSCATALOG_SEAT_PRIORITY_INTERVAL_SECONDS"
SEAT_PREFERRED_TERM_ENV = "CLASSCATALOG_SEAT_PREFERRED_TERM"  # SPRING_SEAT_REFRESH_PRIORITY_V1
SEAT_INTEREST_TTL_ENV = "CLASSCATALOG_SEAT_INTEREST_TTL_SECONDS"
SEAT_BROWSER_POLL_ENV = "CLASSCATALOG_SEAT_BROWSER_POLL_SECONDS"
SEAT_STALE_AFTER_ENV = "CLASSCATALOG_SEAT_STALE_AFTER_SECONDS"
SEAT_HTTP_TIMEOUT_ENV = "CLASSCATALOG_SEAT_HTTP_TIMEOUT_SECONDS"
SEAT_HTTP_RETRIES_ENV = "CLASSCATALOG_SEAT_HTTP_GET_RETRIES"

DEFAULT_REQUEST_DELAY_SECONDS = 0.75
DEFAULT_PRIORITY_INTERVAL_SECONDS = 180.0
DEFAULT_INTEREST_TTL_SECONDS = 900.0
DEFAULT_BROWSER_POLL_SECONDS = 30
DEFAULT_STALE_AFTER_SECONDS = 1800
DEFAULT_CACHE_FLUSH_SECONDS = 30.0
DEFAULT_STATUS_COUNTS_CACHE_SECONDS = 10.0  # BACKEND_PERFORMANCE_PATCH_1
MAX_RETAINED_SEAT_FAILURES = 100
# SEAT_REFRESH_PATCH_3: bounded source retries and admin-only diagnostics.
SLOW_SEAT_REFRESH_SECONDS = 20.0
# CLASSCATALOG_SEAT_OPTIONAL_RECOVERY_GUARD_V1: only defer EXTRA
# fallback calls; never interrupt an in-flight PeopleSoft request.
SEAT_OPTIONAL_RECOVERY_BUDGET_SECONDS = 50.0
SEAT_OPTIONAL_RECOVERY_COOLDOWN_SECONDS = 300.0
SEAT_FAILURE_COOLDOWN_SECONDS = 60.0
SEAT_FAILURE_COOLDOWN_MAX_SECONDS = 1800.0
# Confirmed source-inventory drift is retried periodically, but not every minute.
SEAT_INVENTORY_MISMATCH_COOLDOWN_SECONDS = 1800.0
SEAT_INVENTORY_MISMATCH_COOLDOWN_MAX_SECONDS = 21600.0
# Allow at most one expensive empty-page fresh-subject recovery every two minutes.
SEAT_EMPTY_GRID_RECOVERY_GLOBAL_INTERVAL_SECONDS = 120.0
SEAT_EMPTY_GRID_PRECHECK_MAX_AGE_SECONDS = 60.0
# Bound expensive per-section PeopleSoft modal requests on linked options.
MAX_LINKED_SEAT_MODAL_LOOKUPS_PER_SOURCE = 4
# A bounded share of ordinary root selections, not additional worker jobs.
SEAT_TAIL_INTERVAL = 5
SEAT_TAIL_AGE_SECONDS = 3 * 86400.0
SEAT_TAIL_REVISIT_SECONDS = 1800.0

class SeatRefreshRecoveryDeferredError(RuntimeError):
    """A slow failed seat fetch is deferred instead of starting more fallback calls."""

    def __init__(self, *, stage: str, elapsed_seconds: float) -> None:
        self.stage = stage
        self.elapsed_seconds = elapsed_seconds
        super().__init__(
            f"Skipped optional {stage} after {elapsed_seconds:.1f}s spent on this source"
        )


class SeatInventoryMismatchError(ResultParseError):
    """Correct-course-and-term evidence disagrees with stored class inventory.

    Either a complete grid displays other class numbers, or SDSU explicitly
    says "No scheduled classes" in the course option message field. This is a
    review signal, NOT permission to hide/remove classes or change their seats.
    """

    def __init__(
        self, *, course_code: str, term: str,
        expected_class_numbers: set[str], observed_class_numbers: set[str],
        reason: str = "different_class_numbers",
    ) -> None:
        self.course_code = course_code
        self.term = term
        self.reason = reason
        self.expected_class_numbers = tuple(sorted(expected_class_numbers))
        self.observed_class_numbers = tuple(sorted(observed_class_numbers))
        super().__init__(
            "The course-information page contains none of the expected class numbers. "
            f"Course={course_code}, term={term}, reason={reason}, "
            f"expected={self.expected_class_numbers}, observed={self.observed_class_numbers}."
        )


class SeatUnverifiedEmptyGridError(ResultParseError):
    """Empty course page was not independently verified as missing inventory.

    Preserve historical seats and do NOT create disappearance evidence. This
    happens when fresh discovery is unavailable, throttled, or inconclusive.
    """

    def __init__(
        self, *, course_code: str, term: str,
        expected_class_numbers: set[str], recovery_status: str,
    ) -> None:
        self.course_code = course_code
        self.term = term
        self.reason = "no_scheduled_classes"
        self.recovery_status = recovery_status
        self.expected_class_numbers = tuple(sorted(expected_class_numbers))
        self.observed_class_numbers: tuple[str, ...] = ()
        super().__init__(
            f"Unverified empty course listing for {course_code}, term={term}, "
            f"recovery_status={recovery_status}. No missing-section conclusion."
        )


LOGGER = logging.getLogger(__name__)

# Max routine pages in a row from one semester + subject before affinity pauses.
SEAT_ROUTINE_SUBJECT_BATCH_MAX = 8
SEAT_INVENTORY_RETRY_LANE_INTERVAL = 5
SEAT_PROVEN_ROUTINE_BATCH_MAX = 3
# SEAT_BOUNDED_SUBJECT_BATCH_V2: limit the age gap and overtaking cost per batch.
SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS = 900.0
SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES = 12
# CLASSCATALOG_BOUNDED_VIEWED_REFRESH_V1: guarantee periodic catalog-wide progress.
SEAT_MAX_VIEWED_BURST = 4
# CLASSCATALOG_VERIFIED_SUBJECT_SESSION_REUSE_V1: experimental, OFF by default.
SEAT_SUBJECT_SESSION_REUSE_ENV = "CLASSCATALOG_SEAT_REUSE_SUBJECT_SESSION"

# CLASSCATALOG_GUARDED_SUBJECT_REUSE_V2: only the optional no-reset path.
SEAT_REUSE_MAX_CONSECUTIVE = 3
SEAT_REUSE_COOLDOWN_SECONDS = 900.0
SEAT_INCOMPLETE_REUSE_HINT_SECONDS = 3600.0


class _SubjectReuseGuard:
    """Single worker state; caller holds SeatRefreshService._lock."""
    def __init__(self) -> None:
        self.streak = 0
        self.blocked_until = 0.0
        self.last_reason = None

    def fresh(self) -> None:
        self.streak = 0

    def reject(self, reason: str, now: float) -> None:
        self.fresh()
        self.blocked_until = max(self.blocked_until, now + SEAT_REUSE_COOLDOWN_SECONDS)
        self.last_reason = reason

    def blocked(self, now: float, *, same_term: bool, exact_source: bool,
                generation_matches: bool) -> str | None:
        if now < self.blocked_until:
            return "cooldown"
        if not same_term:
            return "term"
        if not exact_source:
            return "source"
        if not generation_matches:
            return "generation"
        if self.streak >= SEAT_REUSE_MAX_CONSECUTIVE:
            return "limit"
        return None

    def verified(self) -> None:
        self.streak += 1


def _has_explicit_no_scheduled_classes_message(html: str) -> bool:
    """Recognize SDSU's *course-option* empty state, not generic page text.

    The page also contains hidden widgets labeled 'No results to display'.
    Only SSR_CLSRCH_F_WK_SSR_MSG_TEXT is suitable evidence that the current
    course view explicitly lists no scheduled classes. Even this is only a
    review signal: PeopleSoft filters may be responsible for an empty view.
    """
    soup = BeautifulSoup(html, 'html.parser')
    status = soup.find(id='SSR_CLSRCH_F_WK_SSR_MSG_TEXT')
    if status is None:
        return False
    message = ' '.join(status.get_text(' ', strip=True).split()).casefold()
    return message == 'no scheduled classes'


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(float(raw), minimum)
    except ValueError:
        return default


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(int(raw), minimum)
    except ValueError:
        return default


def seat_refresh_env_enabled(default: bool = True) -> bool:
    raw = os.getenv(SEAT_REFRESH_ENABLED_ENV)
    if raw is None:
        return default
    return raw.strip().casefold() not in {"0", "false", "no", "off", "disabled"}


def resolve_seat_cache_path() -> Path:
    configured = os.getenv(SEAT_CACHE_PATH_ENV)
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).parent / "data" / "seat_cache.json"


def is_course_info_url(value: str | None) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    host = (parsed.hostname or "").casefold()
    is_sdsu_host = host == "sdsu.edu" or host.endswith(".sdsu.edu")
    return (
        parsed.scheme.casefold() == "https"
        and is_sdsu_host
        and "SSR_CRSE_INFO_FL.GBL" in parsed.path.upper()
    )


@dataclass(frozen=True, slots=True)
class SeatSource:
    url: str
    course_codes: tuple[str, ...]
    schedule_to_term: Mapping[str, str]
    recovery_detail_url: str | None = None
    recovery_subject: str | None = None
    recovery_term: str | None = None
    recovery_term_code: str | None = None


class SeatRefreshService:
    """Low-rate rolling seat refresh over persisted SDSU Course Information URLs."""

    def __init__(
        self,
        repository: CourseRepository,
        *,
        cache_path: Path | None = None,
        instructor_cache_path: Path | None = None,
        request_delay_seconds: float | None = None,
        priority_interval_seconds: float | None = None,
        interest_ttl_seconds: float | None = None,
        browser_poll_seconds: int | None = None,
        stale_after_seconds: int | None = None,
        preferred_term: str | None = None,
        session_factory=None,
    ) -> None:
        self.repository = repository
        self.cache_path = cache_path or resolve_seat_cache_path()
        self.instructor_cache_path = instructor_cache_path or resolve_instructor_cache_path()
        self.request_delay_seconds = (
            request_delay_seconds
            if request_delay_seconds is not None
            else _env_float(SEAT_REQUEST_DELAY_ENV, DEFAULT_REQUEST_DELAY_SECONDS)
        )
        self.priority_interval_seconds = (
            priority_interval_seconds
            if priority_interval_seconds is not None
            else _env_float(SEAT_PRIORITY_INTERVAL_ENV, DEFAULT_PRIORITY_INTERVAL_SECONDS)
        )
        self.interest_ttl_seconds = (
            interest_ttl_seconds
            if interest_ttl_seconds is not None
            else _env_float(SEAT_INTEREST_TTL_ENV, DEFAULT_INTEREST_TTL_SECONDS)
        )
        self.browser_poll_seconds = (
            browser_poll_seconds
            if browser_poll_seconds is not None
            else _env_int(SEAT_BROWSER_POLL_ENV, DEFAULT_BROWSER_POLL_SECONDS, minimum=15)
        )
        self.stale_after_seconds = (
            stale_after_seconds
            if stale_after_seconds is not None
            else _env_int(SEAT_STALE_AFTER_ENV, DEFAULT_STALE_AFTER_SECONDS, minimum=60)
        )
        self._session_factory = session_factory or self._default_session_factory
        self.subject_session_reuse_enabled = (
            os.getenv(SEAT_SUBJECT_SESSION_REUSE_ENV, "0").strip().lower()
            in {"1", "yes", "true", "on"}
        )
        self._subject_reuse_guard = _SubjectReuseGuard()
        self._instructor_records = load_instructor_cache(self.instructor_cache_path)
        self.repository.apply_instructor_updates({
            key: str(raw.get("instructor") or "")
            for key, raw in self._instructor_records.items()
        })
        self._lock = RLock()
        self._stop = Event()
        self._wake = Event()
        self._thread: Thread | None = None
        self._sources = self._build_sources()
        # A single saved URL can collapse duplicate class numbers across terms.
        # Check the original inventory, not just SeatSource.schedule_to_term.
        self._reuse_exact_source_urls = set()
        if self.subject_session_reuse_enabled:
            identities = {}
            for section in self.repository.sections:
                url = section.source_url
                if url not in self._sources:
                    continue
                identity = (section.term, section.term_code, section.subject,
                            section.course_code, section.crse_id, section.crse_offer_nbr,
                            section.acad_career)
                identities.setdefault(url, set()).add(identity)
            self._reuse_exact_source_urls = {
                url for url, values in identities.items()
                if len(values) == 1 and all(next(iter(values)))
            }
        # Routine refresh scheduling: Spring first and four preferred pages for
        # each non-preferred page. Manual and actively viewed pages retain
        # their existing higher-priority queues. Other terms never starve.
        configured_term = (
            preferred_term if preferred_term is not None
            else os.getenv(SEAT_PREFERRED_TERM_ENV, "")
        ).strip()
        spring_terms = [
            term for term in self.repository.options().terms
            if term.startswith("Spring ")
        ]
        self.preferred_term = configured_term or (spring_terms[-1] if spring_terms else "")
        preferred_term_codes = {
            section.term_code or section.term
            for section in self.repository.sections
            if section.term == self.preferred_term
        }
        self._preferred_sources = tuple(
            url for url, source in self._sources.items()
            if any(code in preferred_term_codes for code in source.schedule_to_term.values())
        )
        preferred_set = set(self._preferred_sources)
        self._other_sources = tuple(url for url in self._sources if url not in preferred_set)
        self._routine_turn = 0
        self._consecutive_viewed_selections = 0
        # CLASSCATALOG_CONTEXT_FOLLOWUP_V1: at most one same-subject follow-up per viewed success.
        self._context_followup_after: tuple[str, float] | None = None
        # CLASSCATALOG_ROUTINE_SPRING_CONTEXT_FOLLOWUP_V1: one bounded Spring routine sibling on a verified success.
        self._routine_followup_after: tuple[str, float] | None = None
        self._proven_extra_followup_after: tuple[str, float] | None = None
        # CLASSCATALOG_VIEWED_CHAIN_CONTEXT_V1: one extra verified Spring sibling after viewed follow-up.
        self._routine_followup_from_viewed = False
        self._preferred_cursor = 0
        self._other_cursor = 0
        # Unique refreshable physical seats and source URLs by semester.
        # This is built once; duplicate/cross-listed section rows count once.
        code_to_name = {
            section.term_code or section.term: section.term
            for section in self.repository.sections
        }
        keys_by_term: dict[str, set[tuple[str, str]]] = {}
        sources_by_term: dict[str, set[str]] = {}
        self._source_term_names: dict[str, tuple[str, ...]] = {}
        for url, source in self._sources.items():
            names: set[str] = set()
            for schedule, code in source.schedule_to_term.items():
                name = code_to_name.get(code, code)
                names.add(name)
                keys_by_term.setdefault(name, set()).add((code, schedule))
                sources_by_term.setdefault(name, set()).add(url)
            self._source_term_names[url] = tuple(sorted(names))
        self._term_physical_keys = {
            name: tuple(sorted(keys)) for name, keys in keys_by_term.items()
        }
        self._term_source_pages = {
            name: frozenset(urls) for name, urls in sources_by_term.items()
        }
        # Rotate non-preferred semesters separately. The old single _other_sources
        # queue placed thousands of Fall pages before Summer and Winter, causing
        # those terms to wait for a nearly complete Fall sweep.
        self._other_term_sources: dict[str, tuple[str, ...]] = {}
        assigned_other_urls: set[str] = set()
        for name in sorted(self._term_source_pages):
            if name == self.preferred_term:
                continue
            urls = tuple(
                url for url in self._other_sources
                if url in self._term_source_pages[name] and url not in assigned_other_urls
            )
            if urls:
                self._other_term_sources[name] = urls
                assigned_other_urls.update(urls)
        self._other_term_order = tuple(self._other_term_sources)
        self._other_term_turn = 0
        self._other_term_cursors = {name: 0 for name in self._other_term_order}
        self._source_by_schedule: dict[str, set[str]] = {}
        self._source_by_term_schedule: dict[tuple[str, str], set[str]] = {}
        self._source_by_course_code: dict[str, set[str]] = {}
        for url, source in self._sources.items():
            for schedule_number in source.schedule_to_term:
                self._source_by_schedule.setdefault(schedule_number, set()).add(url)
                name = code_to_name.get(source.schedule_to_term[schedule_number], "")
                self._source_by_term_schedule.setdefault((name, schedule_number), set()).add(url)
            for course_code in source.course_codes:
                normalized_code = " ".join(course_code.strip().upper().split())
                self._source_by_course_code.setdefault(normalized_code, set()).add(url)
        # Build once; do not rescan all 6,000+ source pages on each selection.
        sources_by_context: dict[tuple[str, str, str], list[str]] = {}
        for url, source in self._sources.items():
            context = self._seat_source_context(source)
            if context is not None:
                sources_by_context.setdefault(context, []).append(url)
        self._sources_by_context = {
            context: tuple(urls) for context, urls in sources_by_context.items()
        }

        self._records: dict[tuple[str, str], dict[str, object]] = {}
        self._source_last_success: dict[str, float] = {}
        # CLASSCATALOG_SINGLE_WORKER_PRIORITY_EFFICIENCY_V1
        # A verified exact-class modal is NOT a full-course success. Keep
        # this marker separate to unlock one bounded same-subject follow-up.
        self._source_last_viewed_verified: dict[str, float] = {}
        self._source_last_attempt: dict[str, float] = {}
        self._source_retry_after: dict[str, float] = {}
        self._source_failure_streak: dict[str, int] = {}
        self._inventory_retry_sources: set[str] = set()
        self._inventory_retry_turns: dict[tuple[str, str | None], int] = {}
        self._term_attempts: dict[str, int] = {}
        self._term_successes: dict[str, int] = {}
        self._term_failures: dict[str, int] = {}
        self._successful_since_start: set[str] = set()
        self._recent_durations: deque[float] = deque(maxlen=100)
        self._slow_refresh_attempts = 0
        self._term_snapshot: list[dict[str, object]] | None = None
        self._term_snapshot_built_at = 0.0
        self._term_snapshot_records = -1
        self._resolved_url_by_source: dict[str, str] = {}
        self._last_empty_recovery_attempt_monotonic = float("-inf")
        self._empty_grid_recovery_successes = 0
        # Inventory signals are *not* evidence sufficient to hide a class.
        # Persist per-source only, bounded by the refreshable source count.
        self._missing_numbers_by_source: dict[str, set[str]] = {}
        self._unlisted_numbers_by_source: dict[str, set[str]] = {}
        self._interests: dict[str, float] = {}
        # Remember which exact physical classes were viewed, not just their shared
        # course source. A single course page can contain dozens of linked sections.
        self._viewed_class_expirations: dict[tuple[str, str], float] = {}
        # Failed exact-class modal lookups should not monopolize future refreshes.
        self._linked_modal_retry_after: dict[tuple[str, str], float] = {}
        # CLASSCATALOG_SEAT_FRESHNESS_ARCH_V1: persistent browser-saved demand is
        # lower priority than visible classes and bounded by routine turns.
        self._saved_interests: dict[str, float] = {}
        self._manual_queue: deque[str] = deque()
        self._next_selected_was_manual = False
        self._next_selected_routine_root = False
        self._routine_root_bypassed: set[str] = set()
        self._tail_turns: dict[tuple[str, str | None], int] = {}
        self._tail_last_selected: dict[str, float] = {}
        self._tail_selected_url: str | None = None
        self._cycle_seen: set[str] = set()
        self._last_full_cycle_at: float | None = None
        self._last_attempt_at: float | None = None
        self._last_success_at: float | None = None
        self._last_error: str | None = None
        self._last_source: str | None = None
        self._last_course: str | None = None
        self._last_refresh_duration_seconds: float | None = None
        self._last_sections_updated = 0
        self._last_instructor_updates = 0
        self._successful_sources = 0
        self._failed_sources = 0
        # SEAT_SUBJECT_BATCH_TELEMETRY_V1: bounded in-memory telemetry and routine subject affinity.
        self._seat_throughput_events: deque[tuple[float, str, int]] = deque(maxlen=10000)
        # Bounded, nonpersistent timing samples: one per context attempt and page call.
        self._seat_stage_durations: deque[tuple[float, str, float]] = deque(maxlen=2000)
        # Independent bounded ring; do not evict legacy timing samples.
        self._subject_context_diagnostics: deque[tuple[float, str, bool, float, str]] = deque(maxlen=2000)
        # One temporary hint per observed inventory context; memory only.
        self._incomplete_reuse_until: dict[tuple[str, str, str], float] = {}
        self._seat_failure_costs: deque[tuple[float, str, float]] = deque(maxlen=2000)
        self._recent_fresh_subject = None  # one worker-local negative hint
        self._recent_subject_parse_cache = None
        self._worker_context_affinity: tuple[str, str, str] | None = None
        self._routine_batch_context: tuple[str, str, str] | None = None
        self._routine_batch_count = 0
        self._requests_completed = 0
        self._failure_history: OrderedDict[str, dict[str, object]] = OrderedDict()
        self._dirty = False
        self._last_flush_monotonic = 0.0
        # CLASSCATALOG_SEAT_STATUS_INDEX_V1: sorted verified timestamps allow O(log n) recounts.
        self._freshness_epochs_by_key: dict[tuple[str, str], float | None] | None = None
        self._freshness_sorted_epochs: list[float] = []
        self._freshness_counts: tuple[int, int, int] | None = None
        self._freshness_built_at = 0.0
        self._freshness_record_total = -1
        self._freshness_cache_hits = 0
        self._freshness_cache_misses = 0
        self._freshness_last_recount_ms = 0.0
        self._retry_checkpoint_path = self.cache_path.with_name(self.cache_path.name + ".retry-hints.json")
        self._retry_checkpoint_keys = self._build_retry_checkpoint_keys()
        self._retry_checkpoint_failed_at: dict[str, float] = {}
        self._retry_checkpoint_restored = 0
        self._retry_checkpoint_last_payload = None
        self._load_cache()
        self._load_retry_checkpoint()
        self._apply_cached_records()

    def _default_session_factory(self) -> SdsuPeopleSoftSession:
        # Seat refresh needs shorter per-request failure bounds than a full
        # structural scrape. Requests' timeout is not a whole-course deadline;
        # changing it here affects only the background seat worker.
        config = SdsuHttpConfig(
            delay_seconds=self.request_delay_seconds,
            jitter_seconds=min(max(self.request_delay_seconds * 0.2, 0.0), 0.25),
            timeout_seconds=_env_float(SEAT_HTTP_TIMEOUT_ENV, 20.0, minimum=8.0),
            max_retries=min(_env_int(SEAT_HTTP_RETRIES_ENV, 1, minimum=0), 2),
        )
        return SdsuPeopleSoftSession(config)

    def _build_sources(self) -> dict[str, SeatSource]:
        raw: dict[str, dict[str, object]] = {}
        for section in self.repository.sections:
            if not is_course_info_url(section.source_url):
                continue
            url = str(section.source_url)
            entry = raw.setdefault(
                url,
                {
                    "course_codes": set(),
                    "schedule_to_term": {},
                    "recovery_detail_url": None,
                    "recovery_subject": None,
                    "recovery_term": None,
                    "recovery_term_code": None,
                },
            )
            entry["course_codes"].add(section.course_code)  # type: ignore[union-attr]
            term_key = section.term_code or section.term
            entry["schedule_to_term"].setdefault(section.schedule_number, term_key)  # type: ignore[union-attr]
            if (
                entry.get("recovery_detail_url") is None
                and section.crse_id
                and section.crse_offer_nbr
                and section.term_code
                and section.acad_career
                and section.schedule_number
            ):
                query = urlencode(
                    {
                        "Page": "SSR_CS_WRAP_FL",
                        "Action": "U",
                        "CRSE_ID": section.crse_id,
                        "CRSE_OFFER_NBR": section.crse_offer_nbr,
                        "STRM": section.term_code,
                        "INSTITUTION": INSTITUTION_CODE,
                        "ACAD_CAREER": section.acad_career,
                        "CLASS_NBR": section.schedule_number,
                        "SEC": section.section_number,
                        "pts_Portal": "EMPLOYEE",
                        "pts_PortalHostNode": "SA",
                        "pts_Market": "GBL",
                    }
                )
                entry["recovery_detail_url"] = f"{DETAIL_URL}?{query}"
                entry["recovery_subject"] = section.subject
                entry["recovery_term"] = section.term
                entry["recovery_term_code"] = section.term_code
        return {
            url: SeatSource(
                url=url,
                course_codes=tuple(sorted(value["course_codes"])),  # type: ignore[arg-type]
                schedule_to_term=dict(value["schedule_to_term"]),  # type: ignore[arg-type]
                recovery_detail_url=(
                    str(value.get("recovery_detail_url"))
                    if value.get("recovery_detail_url")
                    else None
                ),
                recovery_subject=(
                    str(value.get("recovery_subject"))
                    if value.get("recovery_subject")
                    else None
                ),
                recovery_term=(
                    str(value.get("recovery_term"))
                    if value.get("recovery_term")
                    else None
                ),
                recovery_term_code=(
                    str(value.get("recovery_term_code"))
                    if value.get("recovery_term_code")
                    else None
                ),
            )
            for url, value in raw.items()
        }

    @property
    def refreshable_source_count(self) -> int:
        return len(self._sources)

    @property
    def enabled(self) -> bool:
        return bool(self._sources)

    def start(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = Thread(target=self._run, name="classcatalog-seat-refresh", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._flush_cache(force=True)

    def register_interest(
        self, schedule_numbers: Sequence[str], *, section_keys: Sequence[str] = (),
    ) -> int:
        """Prioritize exact term/class pairs; preserve legacy number-only clients.

        A class number can occur in multiple terms. Only unqualified legacy
        requests expand to all of them. Viewed classes keep their exact-class
        modal priority without changing source cooldown or admin precedence.
        """
        now = time.time()
        expires = now + self.interest_ttl_seconds
        added_sources: set[str] = set()
        with self._lock:
            for raw in schedule_numbers:
                schedule = str(raw).strip()
                if not schedule:
                    continue
                for source_url in self._source_by_schedule.get(schedule, ()):
                    self._interests[source_url] = expires
                    self._viewed_class_expirations[(source_url, schedule)] = expires
                    added_sources.add(source_url)
            for raw in section_keys:
                term, separator, schedule = str(raw).strip().rpartition("::")
                if not separator or not term or not schedule:
                    continue
                for source_url in self._source_by_term_schedule.get((term, schedule), ()):
                    self._interests[source_url] = expires
                    self._viewed_class_expirations[(source_url, schedule)] = expires
                    added_sources.add(source_url)
        if added_sources:
            self._wake.set()
        return len(added_sources)

    def register_saved_interest(
        self, schedule_numbers: Sequence[str], *, section_keys: Sequence[str] = (),
    ) -> int:
        """Prioritize browser-saved favorites/schedule without starving routine work.

        This contains no account identifiers and stores no browser state on disk.
        Deduplicate physical class -> source mappings; only source URLs are kept.
        The browser renews this short-lived demand while its tab is active.
        """
        now = time.time()
        expires = now + self.interest_ttl_seconds
        added_sources: set[str] = set()
        with self._lock:
            for raw in schedule_numbers:
                schedule = str(raw).strip()
                if not schedule:
                    continue
                for url in self._source_by_schedule.get(schedule, ()):
                    self._saved_interests[url] = expires
                    added_sources.add(url)
            # Term-qualified keys prevent recycled class numbers in older
            # semesters from becoming priority targets for a saved Spring class.
            for raw in section_keys:
                value = str(raw).strip()
                term, separator, number = value.rpartition("::")
                if not separator or not term or not number:
                    continue
                for url in self._source_by_term_schedule.get((term, number), ()):
                    self._saved_interests[url] = expires
                    added_sources.add(url)
        if added_sources:
            self._wake.set()
        return len(added_sources)

    def request_full_refresh(self) -> int:
        with self._lock:
            queued = set(self._manual_queue)
            candidates = sorted(
                self._sources,
                key=lambda url: self._source_last_success.get(url, 0.0),
            )
            for url in candidates:
                if url not in queued:
                    self._manual_queue.append(url)
            count = len(self._manual_queue)
        self._wake.set()
        return count

    def request_course_refresh(self, course_code: str) -> int:
        """Queue every refreshable page for one course ahead of routine work."""

        normalized_code = " ".join(str(course_code).strip().upper().split())
        with self._lock:
            candidates = sorted(
                self._source_by_course_code.get(normalized_code, ()),
                key=lambda url: self._source_last_success.get(url, 0.0),
            )
            if not candidates:
                return 0

            # Move matching pages to the front even when a full manual sweep has
            # already queued them. This keeps a single-course Admin refresh prompt.
            for url in candidates:
                try:
                    self._manual_queue.remove(url)
                except ValueError:
                    pass
            self._manual_queue.extendleft(reversed(candidates))

        self._wake.set()
        return len(candidates)

    def _tba_instructor_targets(
        self,
    ) -> tuple[set[tuple[str, str]], set[tuple[str, str]], set[str]]:
        all_physical: set[tuple[str, str]] = set()
        refreshable_physical: set[tuple[str, str]] = set()
        source_urls: set[str] = set()
        for section in self.repository.sections:
            if not is_placeholder_instructor(section.instructor):
                continue
            key = (section.term_code or section.term, section.schedule_number)
            all_physical.add(key)
            source_url = str(section.source_url or "")
            if source_url in self._sources:
                refreshable_physical.add(key)
                source_urls.add(source_url)
        return all_physical, refreshable_physical, source_urls

    def request_tba_instructor_refresh(self) -> tuple[int, int]:
        """Queue only course pages that still contain placeholder instructors."""

        _all_physical, refreshable_physical, source_urls = self._tba_instructor_targets()
        with self._lock:
            candidates = sorted(
                source_urls,
                key=lambda url: self._source_last_success.get(url, 0.0),
            )
            for url in candidates:
                try:
                    self._manual_queue.remove(url)
                except ValueError:
                    pass
            self._manual_queue.extendleft(reversed(candidates))
        if candidates:
            self._wake.set()
        return len(candidates), len(refreshable_physical)

    def _inventory_retry_lane_locked(self, urls, cursor_name, now, term):
        """Reserve one in five mixed ordinary routine picks for review retries.

        Return True for review, False for ordinary, None when only one lane
        is ready. Counters are independent for each scheduler pool. Manual,
        viewed and saved selection do not enter this helper.
        """
        if not self._inventory_retry_sources:
            return None
        ordinary = review = False
        for url in urls:
            if self._source_retry_after.get(url, 0.0) > now:
                continue
            if url in self._inventory_retry_sources:
                review = True
            else:
                ordinary = True
            if ordinary and review:
                break
        if not (ordinary and review):
            return None
        key = (cursor_name, term)
        return self._inventory_retry_turns.get(key, 0) >= SEAT_INVENTORY_RETRY_LANE_INTERVAL - 1

    def _record_inventory_retry_selection_locked(self, url, cursor_name, term, lane, now):
        key = (cursor_name, term)
        if lane is not None:
            if lane:
                self._inventory_retry_turns[key] = 0
            else:
                self._inventory_retry_turns[key] = min(
                    SEAT_INVENTORY_RETRY_LANE_INTERVAL - 1,
                    self._inventory_retry_turns.get(key, 0) + 1,
                )
        if url in self._inventory_retry_sources:
            self._seat_throughput_events.append((now, "inventory_retry_selected", 0))
        elif lane is False:
            self._seat_throughput_events.append((now, "inventory_ordinary_selected", 0))

    def _inventory_retry_lane_status_locked(self):
        now = time.time()
        return {
            "schema_version": 1,
            "interval": SEAT_INVENTORY_RETRY_LANE_INTERVAL,
            "tracked_sources": len(self._inventory_retry_sources),
            "restored_retry_deadlines_on_startup": self._retry_checkpoint_restored,
            "active_checkpoint_deadlines": sum(
                self._valid_retry_checkpoint_deadline(failed, self._source_retry_after.get(url), now)
                for url, failed in self._retry_checkpoint_failed_at.items()
            ),
            "eligible_review_sources": sum(
                self._source_retry_after.get(url, 0.0) <= now
                for url in self._inventory_retry_sources
            ),
            "review_selections_last_300s": sum(
                kind == "inventory_retry_selected" for _, kind, _ in self._seat_throughput_events
            ),
            "ordinary_mixed_selections_last_300s": sum(
                kind == "inventory_ordinary_selected" for _, kind, _ in self._seat_throughput_events
            ),
        }

    def _tail_section_keys_locked(self, url, now):
        """Severe individual lag on a previously successful, exact source.

        Missing flags and active class cooldowns are not tail-lane targets.
        They retain their normal inventory-review and retry paths.
        """
        source = self._sources[url]
        success = self._source_last_success.get(url, 0.0)
        if (not success or not now - SEAT_TAIL_AGE_SECONDS <= success <= now - SEAT_TAIL_REVISIT_SECONDS
                or url in self._inventory_retry_sources
                or self._source_retry_after.get(url, 0.0) > now
                or self._interests.get(url, 0.0) > now
                or self._saved_interests.get(url, 0.0) > now
                or now - max(self._source_last_attempt.get(url, 0.0),
                             self._tail_last_selected.get(url, 0.0)) < SEAT_TAIL_REVISIT_SECONDS):
            return ()
        missing = self._missing_numbers_by_source.get(url, ())
        keys = []
        for number, term in source.schedule_to_term.items():
            if (number in missing
                    or self._linked_modal_retry_after.get((url, number), 0.0) > now):
                continue
            key = (term, number)
            stamp = _parse_iso_timestamp(self._records.get(key, {}).get("updated_at"))
            if stamp is None or stamp < now - SEAT_TAIL_AGE_SECONDS:
                keys.append(key)
        if not keys or self._narrow_empty_identity(url, source) is None:
            return ()
        return tuple(keys)

    def _choose_tail_root_locked(self, urls, cursor_name, term, lane, best_url, now):
        """At most one fifth of ordinary roots per pool; no priority/review theft.

        The normal never-successful tier is protected. A separate in-memory
        visit cooldown applies even if context preparation fails. A bounded
        scan occurs only on every fifth eligible ordinary root decision.
        """
        if (lane is True or best_url in self._inventory_retry_sources
                or not self._source_last_success.get(best_url, 0.0)):
            return None
        pool = (cursor_name, term)
        turns = self._tail_turns.get(pool, 0) + 1
        if turns < SEAT_TAIL_INTERVAL:
            self._tail_turns[pool] = turns
            return None
        self._tail_turns[pool] = 0
        candidates = []
        for url in urls:
            keys = self._tail_section_keys_locked(url, now)
            if keys:
                candidates.append((-len(keys), self._tail_last_selected.get(url, 0.0), url))
        if not candidates:
            return None
        _, _, chosen = min(candidates)
        self._tail_last_selected[chosen] = now
        self._tail_selected_url = chosen
        self._seat_throughput_events.append((now, "tail_root_selected", 0))
        return chosen

    def _record_tail_recovery_locked(self, source_url, cache_rows, updates, refreshed_at, now):
        """Count only existing verified commits, before replacing old records."""
        if self._tail_selected_url != source_url:
            return
        expected = self._sources[source_url].schedule_to_term
        recovered = 0
        for key, row in cache_rows.items():
            term, number = key
            if (expected.get(number) != term
                    or row.get("updated_at") != refreshed_at
                    or updates.get(key, {}).get("seat_updated_at") != refreshed_at):
                continue
            before = _parse_iso_timestamp(self._records.get(key, {}).get("updated_at"))
            if before is None or before < now - SEAT_TAIL_AGE_SECONDS:
                recovered += 1
        self._seat_throughput_events.append((now, "tail_root_completed", recovered))

    def _next_ready_routine(
        self,
        urls: tuple[str, ...],
        cursor_name: str,
        now: float,
        *,
        term: str | None = None,
    ) -> str | None:
        """Choose oldest eligible work, with bounded same-subject affinity.

        Spring/other allocation is done by _next_source and is unchanged.
        Manual and viewed requests preempt this routine selection entirely.
        Within each lane, never advance an already-successful page ahead of a
        never-successful page. Within a single freshness tier, permit a bounded
        bypass of similarly aged pages to avoid repeated PeopleSoft rehydrates.
        """
        count = len(urls)
        if not count:
            return None
        cursor = (
            self._other_term_cursors[term]
            if term is not None else getattr(self, cursor_name)
        )
        best_index: int | None = None
        best_age: tuple[float, float] | None = None
        matching_index: int | None = None
        matching_age: tuple[float, float] | None = None
        lane = self._inventory_retry_lane_locked(urls, cursor_name, now, term)
        eligible_ages: list[tuple[float, float]] = []
        active_context = self._worker_context_affinity
        if (
            active_context is not None
            and self._routine_batch_context == active_context
            and self._routine_batch_count >= SEAT_ROUTINE_SUBJECT_BATCH_MAX
        ):
            active_context = None

        for offset in range(count):
            index = (cursor + offset) % count
            url = urls[index]
            if self._source_retry_after.get(url, 0.0) > now:
                continue
            if lane is not None and (url in self._inventory_retry_sources) != lane:
                continue
            age = (
                self._source_last_success.get(url, 0.0),
                self._source_last_attempt.get(url, 0.0),
            )
            if best_age is None or age < best_age:
                best_age = age
                best_index = index
            if active_context is not None:
                eligible_ages.append(age)
                if self._seat_source_context(self._sources[url]) == active_context:
                    if matching_age is None or age < matching_age:
                        matching_index = index
                        matching_age = age
            elif age == (0.0, 0.0):
                # Original fast path when there is no verified session affinity.
                break

        if best_index is None or best_age is None:
            return None
        original_best_index = best_index
        if matching_index is not None and matching_age is not None:
            # A source with no prior successful seat fetch must never be
            # bypassed by one that has already succeeded. Those two groups
            # correspond to distinct freshness tiers.
            if best_age[0] == 0.0:
                same_tier = matching_age[0] == 0.0
                age_gap = matching_age[1] - best_age[1]
            else:
                same_tier = matching_age[0] > 0.0
                age_gap = matching_age[0] - best_age[0]
            if (
                same_tier
                and 0.0 <= age_gap <= SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS
                and sum(age < matching_age for age in eligible_ages)
                    <= SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES
            ):
                best_index = matching_index

        tail = self._choose_tail_root_locked(urls, cursor_name, term, lane, urls[best_index], now)
        if tail is None:
            if term is not None:
                self._other_term_cursors[term] = best_index + 1
            else:
                setattr(self, cursor_name, best_index + 1)
        # Do not move the ordinary cursor on a tail substitution.
        chosen_url = tail if tail is not None else urls[best_index]
        self._record_inventory_retry_selection_locked(chosen_url, cursor_name, term, lane, now)
        if tail is None and best_index != original_best_index:
            # Selection events are not successful refresh events: report them
            # separately in the admin-only throughput telemetry.
            self._seat_throughput_events.append((time.time(), "batch", 0))
        chosen_context = self._seat_source_context(self._sources[chosen_url])
        if chosen_context is None:
            self._routine_batch_context = None
            self._routine_batch_count = 0
        elif chosen_context == self._routine_batch_context:
            self._routine_batch_count += 1
        else:
            self._routine_batch_context = chosen_context
            self._routine_batch_count = 1
        return chosen_url

    def _next_other_term_source(self, now: float) -> str | None:
        """Give each other semester its own turn, skipping cooling pools.

        A course URL shared across terms is assigned to just one pool; a single
        successful request still refreshes all sections represented by that URL.
        """
        count = len(self._other_term_order)
        for _ in range(count):
            name = self._other_term_order[self._other_term_turn % count]
            self._other_term_turn += 1
            url = self._next_ready_routine(
                self._other_term_sources[name], "_other_cursor", now, term=name
            )
            if url is not None:
                return url
        return None

    def _has_stale_viewed_class_locked(self, source_url: str, now: float) -> bool:
        """Avoid costly priority refreshes when every viewed class is fresh.

        An exact-class modal may verify just one physical component,
        not the entire PeopleSoft option grid. Use the per-class verified
        timestamp, not source_last_success, to decide if it needs work.
        Also respect class-level modal cooldown after a failed lookup.
        Caller holds self._lock; no network access occurs here.
        """
        saw_active_view = False
        for number, term_code in self._sources[source_url].schedule_to_term.items():
            if self._viewed_class_expirations.get((source_url, number), 0.0) <= now:
                continue
            saw_active_view = True
            if self._linked_modal_retry_after.get((source_url, number), 0.0) > now:
                continue
            verified_at = _parse_iso_timestamp(
                self._records.get((term_code, number), {}).get("updated_at")
            )
            if verified_at is None or verified_at < now - self.stale_after_seconds:
                return True
        # Keep legacy source-only interest behavior if an integration
        # registered a source without specific physical class keys.
        return not saw_active_view

    def _choose_viewed_source_locked(self, urls: list[str], now: float) -> str:
        """Prefer eligible viewed pages, optionally reusing verified subject context.

        The oldest eligible page wins unless a matching-context page is close in
        age and bypasses at most the same bounded number as routine batching.
        Caller holds self._lock; no PeopleSoft request takes place here.
        """
        attempts = self._source_last_attempt
        chosen = min(urls, key=lambda url: attempts.get(url, 0.0))
        active_context = self._worker_context_affinity
        if active_context is not None:
            matching = [
                url for url in urls
                if self._seat_source_context(self._sources[url]) == active_context
            ]
            if matching:
                candidate = min(matching, key=lambda url: attempts.get(url, 0.0))
                oldest_attempt = attempts.get(chosen, 0.0)
                candidate_attempt = attempts.get(candidate, 0.0)
                older_pages = sum(
                    attempts.get(url, 0.0) < candidate_attempt for url in urls
                )
                if (
                    candidate_attempt >= oldest_attempt
                    and candidate_attempt - oldest_attempt
                        <= SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS
                    and older_pages <= SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES
                ):
                    chosen = candidate
        # Keep a bounded burst of viewed work so routine pages make progress.
        self._consecutive_viewed_selections += 1
        # The next scheduler call may reuse this context only after this
        # exact viewed source has actually completed successfully.
        self._context_followup_after = (chosen, now)
        self._routine_followup_after = None
        self._routine_followup_from_viewed = False
        if self._proven_extra_followup_after is not None:
            self._seat_throughput_events.append((now, "batch_extra_rejected_viewed", 0))
        self._proven_extra_followup_after = None
        self._routine_batch_context = None
        self._routine_batch_count = 0
        self._seat_throughput_events.append((now, "priority", 0))
        return chosen

    def _recent_subject_parse(self, snapshot):
        """One worker-local parsed result; never used to authorize a seat write.

        RawSubjectPages and SubjectScrapeResult are immutable production models.
        Keep the original snapshot timestamp, owner and session generation.
        Do not cache exceptions or extend the lifetime on hits.
        """
        if snapshot is None:
            return None
        client, context, generation, captured, pages = snapshot

        def current():
            return (self._recent_fresh_subject is snapshot
                    and context == self._worker_context_affinity
                    and isinstance(generation, int)
                    and getattr(client, "public_session_generation", None) == generation
                    and 0 <= time.monotonic() - captured <= SEAT_EMPTY_GRID_PRECHECK_MAX_AGE_SECONDS
                    and (pages.term, pages.term_code, pages.subject) == context
                    and pages.exact_facet_applied is True and not pages.verified_absent)

        if not current():
            return None
        cached = self._recent_subject_parse_cache
        if cached is not None and cached[0] is snapshot:
            with self._lock:
                self._seat_throughput_events.append((time.time(), "subject_snapshot_parse_hit", 0))
            return cached[1]
        started = time.monotonic()
        try:
            result = client.parse_subject_pages(pages)
        finally:
            with self._lock:
                self._seat_throughput_events.append((time.time(), "subject_snapshot_parse_attempt", 0))
                self._seat_stage_durations.append((time.time(), "subject_snapshot_parse", time.monotonic() - started))
        # A slow parse may outlive the hint, or a session may have reset.
        if (not current() or (result.term, result.term_code, result.subject) != context):
            return None
        self._recent_subject_parse_cache = (snapshot, result)
        return result

    def _recent_batch_search_locked(self, context):
        """Local scheduling hint only; never authorize a seat or session update."""
        snapshot = self._recent_fresh_subject
        if snapshot is None:
            return None
        client, captured_context, generation, captured, pages = snapshot
        age = time.monotonic() - captured
        if (captured_context != context or context != self._worker_context_affinity
                or not isinstance(generation, int)
                or getattr(client, "public_session_generation", None) != generation
                or not 0 <= age <= SEAT_EMPTY_GRID_PRECHECK_MAX_AGE_SECONDS):
            return None
        try:
            if ((pages.term, pages.term_code, pages.subject) != context
                    or pages.exact_facet_applied is not True or pages.verified_absent):
                return None
            result = self._recent_subject_parse(snapshot)
            if result is None:
                return None
            if ((result.term, result.term_code, result.subject) != context
                    or result.complete is not True):
                return None
            return pages, result
        except Exception:
            return None

    def _batch_offering_proven_locked(self, search, context, url):
        if search is None or url not in self._reuse_exact_source_urls:
            return False
        pages, result = search
        source = self._sources[url]
        try:
            candidates = self._empty_grid_offering_candidates(result, source)
            if candidates is None or len(candidates) != 1:
                return False
            hit = candidates[0]
            if hit.section_count is None or hit.section_count <= 0:
                return False
            expected = parse_qs(urlparse(source.recovery_detail_url).query, keep_blank_values=True)
            observed = parse_qs(urlparse(hit.detail_url).query, keep_blank_values=True)
            if any(len(expected.get(key, ())) != 1 or not expected[key][0]
                   or observed.get(key) != expected[key]
                   for key in ("CRSE_ID", "CRSE_OFFER_NBR", "ACAD_CAREER")):
                return False
            if observed.get("STRM") != [context[1]]:
                return False
            return self._reuse_search_proves_target(pages, result, context, source)
        except Exception:
            return False

    def _choose_context_followup_with_proof_locked(self, context, now, *, require_proof=False):
        """Prefer a proven sibling only inside existing freshness/rank limits.

        Never exclude a source from the normal scheduler. No network calls,
        new identity rules, freshness writes or retry-state modifications.
        """
        eligible = []
        stale_before = now - self.stale_after_seconds
        for url in self._sources_by_context.get(context, ()):
            # Known review work uses its bounded routine retry lane, not bonus slots.
            if url in self._inventory_retry_sources or url in self._interests:
                continue
            if self._source_retry_after.get(url, 0.0) > now:
                continue
            last_attempt = self._source_last_attempt.get(url, 0.0)
            if now - last_attempt < self.priority_interval_seconds:
                continue
            last_success = self._source_last_success.get(url, 0.0)
            if last_success > stale_before:
                continue
            eligible.append(((last_success, last_attempt), url))
        if not eligible:
            return None, False
        # Stable sort retains the legacy ordering for ties.
        eligible.sort(key=lambda item: item[0])
        best_age, best = eligible[0]
        search = self._recent_batch_search_locked(context)
        if self._batch_offering_proven_locked(search, context, best):
            return best, True
        if search is not None:
            older = 0
            previous_age = best_age
            for index, (age, url) in enumerate(eligible[1:], 1):
                if age != previous_age:
                    older, previous_age = index, age
                same_tier = (age[0] == 0.0) == (best_age[0] == 0.0)
                gap = age[1] - best_age[1] if best_age[0] == 0.0 else age[0] - best_age[0]
                if (not same_tier or not 0 <= gap <= SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS
                        or older > SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES):
                    continue
                if self._batch_offering_proven_locked(search, context, url):
                    self._seat_throughput_events.append((now, "batch_proven_reorder", 0))
                    return url, True
        return (None, False) if require_proof else (best, False)

    def _choose_context_followup_locked(self, context, now):
        return self._choose_context_followup_with_proof_locked(context, now)[0]

    def _extra_batch_fair_locked(self, url, now):
        """The new extra slot must also satisfy global preferred-pool fairness."""
        if url not in self._preferred_sources:
            return False
        age = (self._source_last_success.get(url, 0.0),
               self._source_last_attempt.get(url, 0.0))
        ages = [(self._source_last_success.get(other, 0.0),
                 self._source_last_attempt.get(other, 0.0))
                for other in self._preferred_sources
                if self._source_retry_after.get(other, 0.0) <= now
                and other not in self._inventory_retry_sources]
        if not ages:
            return False
        oldest = min(ages)
        same_tier = (age[0] == 0.0) == (oldest[0] == 0.0)
        gap = age[1] - oldest[1] if oldest[0] == 0.0 else age[0] - oldest[0]
        return (same_tier and 0 <= gap <= SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS
                and sum(other < age for other in ages) <= SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES)

    def _context_batch_selection_status_locked(self):
        return {"schema_version": 1,
                "max_proven_routine_batch": SEAT_PROVEN_ROUTINE_BATCH_MAX,
                "proven_reorders_last_300s": sum(kind == "batch_proven_reorder" for _, kind, _ in self._seat_throughput_events),
                "extra_followups_armed_last_300s": sum(kind == "batch_extra_armed" for _, kind, _ in self._seat_throughput_events),
                "extra_followups_selected_last_300s": sum(kind == "batch_extra_selected" for _, kind, _ in self._seat_throughput_events),
                "extra_followup_rejections_last_300s": {
                    reason: sum(kind == "batch_extra_rejected_" + reason for _, kind, _ in self._seat_throughput_events)
                    for reason in ("batch_limit", "other_term_reserved", "no_preferred_pool",
                                   "context_unavailable", "root_not_verified", "no_proven_sibling",
                                   "global_fairness", "manual", "viewed", "saved")},
                "extra_followup_pending": self._proven_extra_followup_after is not None}

    def _take_routine_context_followup_locked(self, now: float) -> str | None:
        """Consume a single pending verified Spring sibling; never chain implicitly.

        The viewed-origin exception may run before another viewed request, but
        only for ONE sibling. Admin manual work always runs before this helper.
        """
        routine_followup = self._routine_followup_after
        viewed_origin = self._routine_followup_from_viewed
        extra = routine_followup is not None and routine_followup == self._proven_extra_followup_after
        self._proven_extra_followup_after = None
        self._routine_followup_after = None
        self._routine_followup_from_viewed = False
        self._proven_extra_followup_after = None
        if routine_followup is None:
            return None
        def reject(reason):
            if extra:
                self._seat_throughput_events.append((now, "batch_extra_rejected_" + reason, 0))
        if extra and self._routine_batch_count >= SEAT_PROVEN_ROUTINE_BATCH_MAX:
            reject("batch_limit")
            return None
        if not self._preferred_sources:
            reject("no_preferred_pool")
            return None
        if self._other_sources and self._routine_turn % 5 == 4:
            reject("other_term_reserved")
            return None
        root_url, selected_at = routine_followup
        context = self._seat_source_context(self._sources[root_url])
        if (context is None or context[0] != self.preferred_term
                or context != self._worker_context_affinity):
            reject("context_unavailable")
            return None
        if self._source_last_success.get(root_url, 0.0) < selected_at:
            reject("root_not_verified")
            return None
        if (self._routine_batch_context == context
                and self._routine_batch_count >= SEAT_ROUTINE_SUBJECT_BATCH_MAX):
            reject("batch_limit")
            return None
        sibling, proven = self._choose_context_followup_with_proof_locked(context, now, require_proof=extra)
        if sibling is None:
            reject("no_proven_sibling")
            return None
        if extra and not self._extra_batch_fair_locked(sibling, now):
            reject("global_fairness")
            return None
        self._consecutive_viewed_selections = 0
        if self._routine_batch_context == context:
            self._routine_batch_count += 1
        else:
            self._routine_batch_context = context
            self._routine_batch_count = 1
        self._routine_turn += 1
        self._seat_throughput_events.append((now, "routine", 0))
        self._seat_throughput_events.append((now, "routine_context_followup", 0))
        if viewed_origin:
            self._seat_throughput_events.append((now, "viewed_chain_followup", 0))
        if extra:
            self._seat_throughput_events.append((now, "batch_extra_selected", 0))
        elif proven and self._routine_batch_count < SEAT_PROVEN_ROUTINE_BATCH_MAX:
            # One additional routine sibling, only after success and live proof.
            # It is NOT a viewed-origin exception: viewed/saved/manual work
            # preempts it, and the reserved other-term slot still wins.
            self._routine_followup_after = (sibling, now)
            self._proven_extra_followup_after = self._routine_followup_after
            self._seat_throughput_events.append((now, "batch_extra_armed", 0))
        return sibling

    def _redirect_routine_root(self, client, source_url, context):
        """One ordinary Spring root may yield its existing slot to a proven sibling.

        This is a scheduling hint only. Never suppress a direct attempt permanently,
        record a failure/success, modify retry deadlines or authorize a seat write.
        Only a fresh, uncapped exact-subject search can supply the proof.
        """
        with self._lock:
            now = time.time()
            source = self._sources[source_url]
            followup = self._routine_followup_after
            if (not self._next_selected_routine_root or self._next_selected_was_manual
                    or self._manual_queue or source_url in self._routine_root_bypassed
                    or context is None or context[0] != self.preferred_term
                    or source_url not in self._preferred_sources
                    or source_url in self._inventory_retry_sources
                    or self._interests.get(source_url, 0.0) > now
                    or self._saved_interests.get(source_url, 0.0) > now
                    or self._source_retry_after.get(source_url, 0.0) > now
                    or followup is None or followup[0] != source_url
                    or self._routine_followup_from_viewed
                    or self._proven_extra_followup_after is not None):
                return source_url
            snapshot = self._recent_fresh_subject
            if snapshot is None or snapshot[0] is not client:
                return source_url
            try:
                if self._narrow_empty_identity(source_url, source) is None:
                    return source_url
                search = self._recent_batch_search_locked(context)
                if search is None:
                    return source_url
                pages, result = search
                if getattr(result, "filtered_result_cap_warning", None) is not False:
                    return source_url
                matches = self._empty_grid_offering_candidates(result, source)
                if matches is None or len(matches) == 1:
                    return source_url
                def age(url):
                    return (self._source_last_success.get(url, 0.0),
                            self._source_last_attempt.get(url, 0.0))
                root_age = age(source_url)
                stale_before = now - self.stale_after_seconds
                if root_age[0] > stale_before:
                    return source_url
                eligible = []
                for url in self._sources_by_context.get(context, ()):
                    if (url == source_url or url not in self._preferred_sources
                            or url in self._inventory_retry_sources
                            or self._interests.get(url, 0.0) > now
                            or self._saved_interests.get(url, 0.0) > now
                            or self._source_retry_after.get(url, 0.0) > now):
                        continue
                    candidate_age = age(url)
                    if (candidate_age[0] > stale_before
                            or now - candidate_age[1] < self.priority_interval_seconds
                            or (candidate_age[0] == 0.0) != (root_age[0] == 0.0)):
                        continue
                    gap = (candidate_age[1] - root_age[1] if root_age[0] == 0.0
                           else candidate_age[0] - root_age[0])
                    if 0 <= gap <= SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS:
                        eligible.append((candidate_age, url))
                chosen = None
                # Limit optional CPU work and keep the global age/overtake guard.
                for _, url in sorted(eligible)[:SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES]:
                    candidate = self._sources[url]
                    identity = self._narrow_empty_identity(url, candidate)
                    if identity is None or not self._batch_offering_proven_locked(search, context, url):
                        continue
                    hits = self._empty_grid_offering_candidates(result, candidate)
                    if (len(hits) != 1 or str(hits[0].acad_career or "") != identity[3]
                            or self._narrow_url_identity(hits[0].detail_url, "SSR_CS_WRAP_FL.GBL") != identity):
                        continue
                    if self._extra_batch_fair_locked(url, now):
                        chosen = url
                    break
                if chosen is None:
                    return source_url
            except Exception:
                # Optional scheduling evidence cannot prevent the original fetch.
                return source_url
            self._routine_root_bypassed.add(source_url)
            self._routine_followup_after = (chosen, followup[1])
            self._seat_throughput_events.append((now, "routine_root_redirected", 0))
            return chosen

    def _next_source(self, iteration: int) -> str | None:
        now = time.time()
        with self._lock:
            self._next_selected_was_manual = False
            self._next_selected_routine_root = False
            self._tail_selected_url = None
            # Admin requests remain absolute priority, even on cooldown.
            while self._manual_queue:
                url = self._manual_queue.popleft()
                if url in self._sources:
                    self._next_selected_was_manual = True
                    # Manual work always preempts and cancels any follow-up.
                    if self._proven_extra_followup_after is not None:
                        self._seat_throughput_events.append((now, "batch_extra_rejected_manual", 0))
                    self._context_followup_after = None
                    self._routine_followup_after = None
                    self._routine_followup_from_viewed = False
                    self._proven_extra_followup_after = None
                    self._routine_batch_context = None
                    self._routine_batch_count = 0
                    self._seat_throughput_events.append((now, "priority", 0))
                    return url

            expired = [url for url, expires in self._interests.items() if expires <= now]
            for url in expired:
                self._interests.pop(url, None)

            # A successful viewed page may be followed by exactly one stale
            # page in the same currently verified PeopleSoft subject.
            followup = self._context_followup_after
            self._context_followup_after = None
            if followup is not None:
                viewed_url, selected_at = followup
                context = self._seat_source_context(self._sources[viewed_url])
                if (
                    context is not None
                    and context == self._worker_context_affinity
                    and max(
                        self._source_last_success.get(viewed_url, 0.0),
                        self._source_last_viewed_verified.get(viewed_url, 0.0),
                    ) >= selected_at
                ):
                    sibling = self._choose_context_followup_locked(context, now)
                    if sibling is not None:
                        self._consecutive_viewed_selections = 0
                        self._routine_batch_context = context
                        self._routine_batch_count = 1
                        self._routine_turn += 1
                        # The very next verified Spring routine slot may
                        # reuse this sibling once, even with viewed work.
                        # This is not an unbounded follow-up chain.
                        self._routine_followup_after = (sibling, now)
                        self._routine_followup_from_viewed = True
                        self._seat_throughput_events.append((now, "routine", 0))
                        self._seat_throughput_events.append((now, "context_followup", 0))
                        return sibling

            # A verified viewed sibling gets at most one extra Spring
            # context-reuse turn before we consider another viewed page.
            # The helper clears its pending state even on failure.
            if self._routine_followup_from_viewed:
                chained = self._take_routine_context_followup_locked(now)
                if chained is not None:
                    return chained

            viewed = [
                url for url in self._interests
                if self._source_retry_after.get(url, 0.0) <= now
                and now - self._source_last_attempt.get(url, 0.0)
                    >= self.priority_interval_seconds
                and self._has_stale_viewed_class_locked(url, now)
            ]
            if viewed and self._consecutive_viewed_selections < SEAT_MAX_VIEWED_BURST:
                return self._choose_viewed_source_locked(viewed, now)

            # Saved favorites and schedule classes are demand-driven, but may
            # consume only the remaining priority-burst budget. A routine slot
            # is guaranteed after four combined viewed/saved selections.
            # A freshly verified saved source does not need another request.
            for url, expires in tuple(self._saved_interests.items()):
                if expires <= now:
                    self._saved_interests.pop(url, None)
            if self._consecutive_viewed_selections < SEAT_MAX_VIEWED_BURST:
                saved = [
                    url for url in self._saved_interests
                    if url not in self._interests
                    and self._source_retry_after.get(url, 0.0) <= now
                    and now - self._source_last_attempt.get(url, 0.0)
                        >= self.priority_interval_seconds
                    and now - self._source_last_success.get(url, 0.0)
                        >= self.stale_after_seconds
                ]
                if saved:
                    def saved_age(url: str) -> tuple[float, float, str]:
                        return (self._source_last_attempt.get(url, 0.0),
                                self._source_last_success.get(url, 0.0), url)
                    oldest = min(saved, key=saved_age)
                    chosen = oldest
                    # Batch saved classes into the already *verified* subject
                    # context, with the same age/overtake limits as routine work.
                    if self._worker_context_affinity is not None:
                        matching = [url for url in saved if
                            self._seat_source_context(self._sources[url])
                            == self._worker_context_affinity]
                        if matching:
                            candidate = min(matching, key=saved_age)
                            baseline = self._source_last_attempt.get(oldest, 0.0)
                            candidate_age = self._source_last_attempt.get(candidate, 0.0)
                            older = sum(saved_age(url) < saved_age(candidate) for url in saved)
                            if (candidate_age >= baseline
                                and candidate_age - baseline <= SEAT_SUBJECT_BATCH_MAX_AGE_GAP_SECONDS
                                and older <= SEAT_SUBJECT_BATCH_MAX_OVERTAKEN_PAGES):
                                chosen = candidate
                                if chosen != oldest:
                                    self._seat_throughput_events.append((now, "batch", 0))
                    self._consecutive_viewed_selections += 1
                    if self._proven_extra_followup_after is not None:
                        self._seat_throughput_events.append((now, "batch_extra_rejected_saved", 0))
                    self._context_followup_after = None
                    self._routine_followup_after = None
                    self._routine_followup_from_viewed = False
                    self._proven_extra_followup_after = None
                    self._routine_batch_context = None
                    self._routine_batch_count = 0
                    self._seat_throughput_events.append((now, "saved", 0))
                    return chosen

            # Standard routine continuation remains below viewed-class
            # priority. The viewed-origin exception was handled above.
            if self._routine_followup_after is not None:
                sibling = self._take_routine_context_followup_locked(now)
                if sibling is not None:
                    return sibling

            if not self._sources:
                return None
            # Preserve the existing 4:1 Spring-to-other *routine* ratio.
            # One routine slot after a viewed burst prevents indefinite starvation.
            use_preferred = bool(self._preferred_sources) and (
                not self._other_sources or self._routine_turn % 5 != 4
            )
            self._routine_turn += 1
            if use_preferred:
                url = self._next_ready_routine(
                    self._preferred_sources, "_preferred_cursor", now
                )
                selected = url if url is not None else self._next_other_term_source(now)
            else:
                selected = self._next_other_term_source(now)
                if selected is None:
                    selected = self._next_ready_routine(
                        self._preferred_sources, "_preferred_cursor", now
                    )
            if selected is not None:
                self._consecutive_viewed_selections = 0
                # Only the NEXT selection can follow this page, and only
                # after its current attempt has succeeded. Never chain.
                # A dedicated tail slot is already an exception to ordinary age order.
                # Do not redirect it or arm extra follow-up work.
                tail_selected = selected == self._tail_selected_url
                self._routine_followup_after = None if tail_selected else (selected, now)
                self._next_selected_routine_root = not tail_selected
                self._routine_followup_from_viewed = False
                self._seat_throughput_events.append((now, "routine", 0))
                return selected
            # If all routine sources are cooling down, do not idle when a
            # viewed source is still eligible for a safe retry.
            if viewed:
                return self._choose_viewed_source_locked(viewed, now)
            return None

    @staticmethod
    def _seat_source_context(source: SeatSource) -> tuple[str, str, str] | None:
        """Term, STRM, subject required to make stored Fluid detail URLs usable.

        Without this context, PeopleSoft can return an unrelated component or
        an empty course grid from an otherwise valid saved course-info URL.
        Do not guess a subject for cross-listed/multi-term sources.
        """
        if (
            len(source.course_codes) == 1
            and source.recovery_term
            and source.recovery_term_code
            and source.recovery_subject
        ):
            return (
                source.recovery_term,
                source.recovery_term_code,
                source.recovery_subject,
            )
        return None

    @staticmethod
    def _reuse_search_proves_target(pages, result, context, source: SeatSource) -> bool:
        """Reject ambiguous/wrong-target searches before using live Fluid state.

        Course identity comes from a freshly returned exact-subject result row,
        not the URL alone. Final seat updates *also* require the existing
        verified course/term/class-number checks in _refresh_source.
        """
        term, strm, subject = context
        if (
            pages.verified_absent or pages.subject != subject
            or pages.term != term or pages.term_code != strm
            or result.term != term or result.term_code != strm
            or result.subject != subject or result.complete is not True
            or not result.courses or not source.recovery_detail_url
        ):
            return False
        identifiers = parse_qs(urlparse(source.recovery_detail_url).query)
        crse_id = (identifiers.get("CRSE_ID") or [""])[0]
        offer = (identifiers.get("CRSE_OFFER_NBR") or [""])[0]
        if not crse_id or not offer:
            return False
        # parse_result_rows fills hit.term/term_code from the request. Require
        # independent evidence from the actual returned detail link as well.
        career = identifiers.get("ACAD_CAREER")
        if not career or len(career) != 1 or not career[0]:
            return False
        for hit in result.courses:
            if not (hit.term == term and hit.term_code == strm and hit.subject == subject
                    and hit.course_code in source.course_codes
                    and str(hit.crse_id or "") == crse_id
                    and str(hit.crse_offer_nbr or "") == offer):
                continue
            detail_url = getattr(hit, "detail_url", None)
            if not detail_url:
                continue
            observed = parse_qs(urlparse(detail_url).query, keep_blank_values=True)
            if (observed.get("STRM") == [strm]
                    and observed.get("CRSE_ID") == [crse_id]
                    and observed.get("CRSE_OFFER_NBR") == [offer]
                    and observed.get("ACAD_CAREER") == career):
                return True
        return False

    def _remember_incomplete_reuse_subject(self, context: tuple[str, str, str]) -> None:
        """A temporary negative hint, never proof of missing inventory or seats."""
        with self._lock:
            self._incomplete_reuse_until[context] = time.monotonic() + SEAT_INCOMPLETE_REUSE_HINT_SECONDS

    def _adaptive_reuse_status_locked(self) -> dict[str, object]:
        now = time.monotonic()
        for context, until in tuple(self._incomplete_reuse_until.items()):
            if until <= now:
                del self._incomplete_reuse_until[context]
        return {
            "schema_version": 1,
            "hint_seconds": SEAT_INCOMPLETE_REUSE_HINT_SECONDS,
            "active_subject_contexts": len(self._incomplete_reuse_until),
            "skipped_last_300s": sum(kind == "reuse_blocked_incomplete_subject" for _, kind, _ in self._seat_throughput_events),
            "inventory_review_skipped_last_300s": sum(kind == "reuse_blocked_inventory_review" for _, kind, _ in self._seat_throughput_events),
        }

    @staticmethod
    def _failure_cost_category(exc: BaseException) -> str:
        # Fixed categories only. Never publish exception messages or URLs.
        if isinstance(exc, SeatUnverifiedEmptyGridError):
            status = exc.recovery_status
            if status in {
                "missing_recovery_metadata", "ambiguous_source_term", "global_rate_limit",
                "incomplete_or_wrong_subject_search", "missing_course_identity",
                "course_offering_not_unique_or_missing", "unsafe_fresh_detail_url",
                "fresh_detail_still_empty", "fresh_detail_not_verified", "invalid_recovered_info_url",
                "recovery_budget_exceeded", "fresh_recovery_failed",
                "recent_subject_capped", "recent_subject_offering_not_unique_or_missing",
                "narrow_search_not_verified", "narrow_grid_not_verified",
            }:
                return "empty_grid:" + status
            return "empty_grid:other"
        if isinstance(exc, SeatInventoryMismatchError):
            return "inventory_mismatch"
        if isinstance(exc, SeatRefreshRecoveryDeferredError):
            return "recovery_deferred"
        if isinstance(exc, PeopleSoftCircuitBreakerOpen):
            return "upstream_circuit_breaker"
        if isinstance(exc, PeopleSoftTransientError):
            return "upstream_transient"
        if isinstance(exc, CourseOptionPaginationError):
            return "pagination_error"
        if isinstance(exc, PeopleSoftSessionError):
            return "session_error"
        if isinstance(exc, ResultParseError):
            return "parse_error"
        return "other"

    def _failure_cost_summary_locked(self) -> dict[str, object]:
        cutoff = time.monotonic() - 300.0
        samples = self._seat_failure_costs
        while samples and samples[0][0] < cutoff:
            samples.popleft()
        grouped: dict[str, list[float]] = {}
        for _, category, duration in samples:
            grouped.setdefault(category, []).append(duration)
        return {
            "schema_version": 1,
            "window_seconds": 300,
            "attempts": len(samples),
            "seconds": round(sum(duration for _, _, duration in samples), 3),
            "categories": {
                category: {"attempts": len(rows), "seconds": round(sum(rows), 3),
                           "avg_seconds": round(sum(rows) / len(rows), 3),
                           "max_seconds": round(max(rows), 3)}
                for category, rows in sorted(grouped.items())
            },
        }

    def _guarded_subject_reuse_allowed(self, client, previous_context, context,
                                       source: SeatSource, prepared_generation) -> bool:
        generation = getattr(client, "public_session_generation", None)
        with self._lock:
            reason = self._subject_reuse_guard.blocked(
                time.monotonic(), same_term=previous_context[:2] == context[:2],
                exact_source=(source.url in self._reuse_exact_source_urls
                              and set(source.schedule_to_term.values()) == {context[1]}),
                generation_matches=isinstance(generation, int) and generation == prepared_generation,
            )
            if reason is not None:
                self._seat_throughput_events.append((time.time(), "reuse_blocked_" + reason, 0))
                return False
            # Review sources may have stale or ambiguous inventory. Do not spend
            # a speculative no-reset transition on one. The caller still runs
            # its ordinary fresh preparation; no cooldown or priority changes.
            if source.url in self._inventory_retry_sources:
                self._seat_throughput_events.append((time.time(), "reuse_blocked_inventory_review", 0))
                return False
            # The global guard always takes precedence. A negative hint
            # can only deny optional reuse, never authorize it.
            until = self._incomplete_reuse_until.get(context, 0.0)
            if time.monotonic() < until:
                self._seat_throughput_events.append((time.time(), "reuse_blocked_incomplete_subject", 0))
                return False
            self._incomplete_reuse_until.pop(context, None)
            return True

    def _reject_subject_reuse(self, reason: str) -> None:
        with self._lock:
            self._subject_reuse_guard.reject(reason, time.monotonic())
            self._seat_throughput_events.append((time.time(), "reuse_cooldown", 0))

    @staticmethod
    def _reuse_search_rejection_reason(pages, result, context, source: SeatSource) -> str:
        """Explain a false proof, without changing the authoritative V2 predicate.

        For multiple rows, report the first failure at the deepest matching
        stage. Requested term metadata alone is not independent evidence.
        Never return a URL, response body, cookie or arbitrary exception text.
        """
        term, strm, subject = context
        if pages.verified_absent:
            return "verified_absent_subject"
        if pages.subject != subject or result.subject != subject:
            return "subject_mismatch"
        if (pages.term != term or pages.term_code != strm
                or result.term != term or result.term_code != strm):
            return "requested_term_metadata_mismatch"
        if result.complete is not True:
            return "incomplete_subject_result"
        if not result.courses:
            return "empty_subject_result"
        if not source.recovery_detail_url:
            return "missing_source_detail_url"
        identifiers = parse_qs(urlparse(source.recovery_detail_url).query)
        crse_id = (identifiers.get("CRSE_ID") or [""])[0]
        offer = (identifiers.get("CRSE_OFFER_NBR") or [""])[0]
        if not crse_id or not offer:
            return "missing_source_offering_identity"
        career = identifiers.get("ACAD_CAREER")
        if not career or len(career) != 1 or not career[0]:
            return "missing_or_ambiguous_source_career"

        best_depth, best_reason = -1, "missing_target_course"
        for hit in result.courses:
            if hit.course_code not in source.course_codes:
                depth, reason = 0, "missing_target_course"
            elif hit.term != term or hit.term_code != strm or hit.subject != subject:
                depth, reason = 1, "target_row_metadata_mismatch"
            elif str(hit.crse_id or "") != crse_id:
                depth, reason = 2, "target_course_id_mismatch"
            elif str(hit.crse_offer_nbr or "") != offer:
                depth, reason = 3, "target_offering_mismatch"
            elif not getattr(hit, "detail_url", None):
                depth, reason = 4, "missing_returned_detail_url"
            else:
                observed = parse_qs(urlparse(hit.detail_url).query, keep_blank_values=True)
                if not observed.get("STRM") or observed["STRM"] == [""]:
                    depth, reason = 5, "missing_independent_term_evidence"
                elif observed.get("STRM") != [strm]:
                    depth, reason = 5, "returned_url_term_mismatch"
                elif observed.get("CRSE_ID") != [crse_id]:
                    depth, reason = 6, "returned_url_course_id_mismatch"
                elif observed.get("CRSE_OFFER_NBR") != [offer]:
                    depth, reason = 7, "returned_url_offering_mismatch"
                elif not observed.get("ACAD_CAREER") or observed["ACAD_CAREER"] == [""]:
                    depth, reason = 8, "missing_returned_career"
                elif observed.get("ACAD_CAREER") != career:
                    depth, reason = 8, "returned_url_career_mismatch"
                else:
                    # Defensive: a false result from the authoritative predicate
                    # should not have a fully matching row. Do not accept it here.
                    depth, reason = 9, "unclassified_proof_rejection"
            if depth > best_depth:
                best_depth, best_reason = depth, reason
        return best_reason

    def _record_subject_context_diagnostic(
        self, phase: str, success: bool, started: float, reason: str = "",
    ) -> None:
        finished = time.monotonic()
        with self._lock:
            self._subject_context_diagnostics.append((
                finished, phase, success, max(0.0, finished - started), reason,
            ))

    def _subject_context_diagnostics_locked(self) -> dict[str, object]:
        """Monotonic five-minute samples; phases do not overlap each other.

        Failed preparations are a separate end-to-end rollup and MUST NOT be
        added to phase durations. All samples are recorded at completion.
        """
        cutoff = time.monotonic() - 300.0
        samples = self._subject_context_diagnostics
        while samples and samples[0][0] < cutoff:
            samples.popleft()
        phases = (
            "fresh", "reuse_verified", "reuse_rejected", "fallback_fresh",
            "reuse_internal_reset", "reuse_aborted",
        )
        groups = {phase: [] for phase in (*phases, "failed_preparation")}
        reasons: dict[str, int] = {}
        last_reason = None
        for _, phase, success, duration, reason in samples:
            groups[phase].append((success, duration))
            if reason and phase in {"reuse_rejected", "reuse_internal_reset", "reuse_aborted"}:
                reasons[reason] = reasons.get(reason, 0) + 1
                last_reason = reason

        def summarize(rows):
            count = len(rows)
            successes = sum(success for success, _ in rows)
            total = sum(duration for _, duration in rows)
            return {
                "attempts": count, "successes": successes, "failures": count - successes,
                "seconds": round(total, 3),
                "avg_seconds": round(total / count, 3) if count else None,
                "max_seconds": round(max(duration for _, duration in rows), 3) if count else None,
            }

        return {
            "schema_version": 1,
            "window_seconds": 300,
            "phases": {phase: summarize(groups[phase]) for phase in phases},
            "failed_preparations": summarize(groups["failed_preparation"]),
            "reuse_rejection_reasons": dict(sorted(reasons.items())),
            "last_reuse_rejection_reason": last_reason,
        }

    def _prepare_worker_subject(
        self, client: SdsuPeopleSoftSession, context: tuple[str, str, str],
        source: SeatSource, *, can_reuse: bool,
    ) -> bool:
        """Use no-reset search only if valid; otherwise run legacy fresh reset.

        Returns True only when the *same* public session was safely reused.
        A failed/incomplete/wrong-target search never reaches a seat update.
        """
        term, strm, subject = context
        self._recent_fresh_subject = None
        self._recent_subject_parse_cache = None
        preparation_started = time.monotonic()
        fresh_phase = "fresh"
        if can_reuse:
            with self._lock:
                self._seat_throughput_events.append((time.time(), "reuse_attempt", 0))
            reuse_started = time.monotonic()
            generation_before = client.public_session_generation
            reason = "subject_search_error"
            try:
                pages = client.rehydrate_subject_context(
                    term=term, term_code=strm, subject=subject, reset_session=False,
                )
                reason = "subject_parse_error"
                result = client.parse_subject_pages(pages)
                reason = "verification_error"
                if not self._reuse_search_proves_target(pages, result, context, source):
                    # Diagnostics cannot make a rejected proof acceptable or
                    # prevent the mandatory fresh fallback.
                    try:
                        reason = self._reuse_search_rejection_reason(pages, result, context, source)
                    except Exception:
                        reason = "unclassified_proof_rejection"
                    raise ValueError("Reused subject search did not prove the exact offering")
                if client.public_session_generation != generation_before:
                    # The scraper's internal state-recovery already reset the
                    # session. This was a valid fresh setup, not actual reuse.
                    with self._lock:
                        self._seat_throughput_events.append((time.time(), "reuse_internal_reset", 0))
                    self._reject_subject_reuse("internal_reset")
                    self._record_subject_context_diagnostic(
                        "reuse_internal_reset", True, reuse_started, "internal_reset",
                    )
                    LOGGER.info(
                        "seat_subject_session_reuse_internal_reset term=%s subject=%s reason=internal_reset",
                        term, subject,
                    )
                    return False
                with self._lock:
                    self._subject_reuse_guard.verified()
                    self._seat_throughput_events.append((time.time(), "reuse_verified", 0))
                self._record_subject_context_diagnostic("reuse_verified", True, reuse_started)
                return True
            except (PeopleSoftTransientError, PeopleSoftCircuitBreakerOpen) as exc:
                # Respect SDSU throttling and circuit breakers: no immediate
                # extra fresh-session request after a rate-limit/final failure.
                self._reject_subject_reuse("upstream_transient")
                reason = ("upstream_circuit_breaker" if isinstance(exc, PeopleSoftCircuitBreakerOpen)
                          else "upstream_transient")
                self._record_subject_context_diagnostic("reuse_aborted", False, reuse_started, reason)
                self._record_subject_context_diagnostic("failed_preparation", False, preparation_started)
                LOGGER.warning(
                    "seat_subject_session_reuse_rejected term=%s subject=%s reason=%s error_type=%s fallback=false",
                    term, subject, reason, type(exc).__name__,
                )
                raise
            except Exception as exc:
                with self._lock:
                    self._seat_throughput_events.append((time.time(), "reuse_fallback", 0))
                if reason == "incomplete_subject_result":
                    self._remember_incomplete_reuse_subject(context)
                self._reject_subject_reuse("rejected_search")
                self._record_subject_context_diagnostic("reuse_rejected", False, reuse_started, reason)
                LOGGER.warning(
                    "seat_subject_session_reuse_rejected term=%s subject=%s reason=%s error_type=%s fallback=true",
                    term, subject, reason, type(exc).__name__,
                )
                # A failed reused search can leave opaque PeopleSoft state.
                # One fresh reset is mandatory; the existing worker catches
                # failures of this fresh attempt and preserves prior seats.
                fresh_phase = "fallback_fresh"
        fresh_started = time.monotonic()
        with self._lock:
            self._subject_reuse_guard.fresh()
        try:
            fresh_pages = client.rehydrate_subject_context(term=term, term_code=strm, subject=subject)
        except Exception as exc:
            self._record_subject_context_diagnostic(fresh_phase, False, fresh_started)
            self._record_subject_context_diagnostic("failed_preparation", False, preparation_started)
            LOGGER.warning(
                "seat_subject_context_failed term=%s subject=%s phase=%s error_type=%s",
                term, subject, fresh_phase, type(exc).__name__,
            )
            raise
        self._recent_fresh_subject = (client, context, getattr(client, "public_session_generation", None),
                                      time.monotonic(), fresh_pages)
        self._record_subject_context_diagnostic(fresh_phase, True, fresh_started)
        return False

    def _run(self) -> None:
        # SEAT_WORKER_SUBJECT_CONTEXT_V1: prime PeopleSoft before stored URLs.
        # Preserve manual requests, student interest, and the existing 4:1
        # semester scheduler. Only reuse context for consecutive matching
        # term/subject requests in the *same* live PeopleSoft session.
        iteration = 0
        while not self._stop.is_set():
            try:
                with self._session_factory() as client:
                    self._recent_fresh_subject = None
                    self._recent_subject_parse_cache = None
                    client.bootstrap()
                    active_context: tuple[str, str, str] | None = None
                    healthy_session = False
                    prepared_generation = None
                    reused_context = False
                    with self._lock:
                        self._subject_reuse_guard.fresh()
                    self._worker_context_affinity = None
                    while not self._stop.is_set():
                        source_url = self._next_source(iteration)
                        iteration += 1
                        if source_url is None:
                            # A stop request may arrive while choosing the next
                            # source; don't force every test and deployment to
                            # wait the full five-second idle interval.
                            if self._stop.is_set():
                                break
                            self._wake.wait(5.0)
                            self._wake.clear()
                            continue
                        source = self._sources[source_url]
                        needed_context = self._seat_source_context(source)
                        if needed_context is None:
                            # Do not trust any previous subject for an ambiguous
                            # source. Existing per-source recovery remains intact.
                            active_context = None
                            healthy_session = False
                            reused_context = False
                            prepared_generation = None
                            self._worker_context_affinity = None
                        elif needed_context != active_context or (
                            reused_context and source.url not in self._reuse_exact_source_urls
                        ):
                            started = time.monotonic()
                            try:
                                term, term_code, subject = needed_context
                                reused = self._prepare_worker_subject(
                                    client, needed_context, source,
                                    can_reuse=(
                                        self.subject_session_reuse_enabled
                                        and healthy_session
                                        and active_context is not None
                                        and self._worker_context_affinity == active_context
                                        and self._guarded_subject_reuse_allowed(
                                            client, active_context, needed_context, source, prepared_generation,
                                        )
                                    ),
                                )
                            except Exception as exc:
                                # A context failure is a source failure, never
                                # a successful seat refresh or removal signal.
                                active_context = None
                                healthy_session = False
                                reused_context = False
                                prepared_generation = None
                                self._worker_context_affinity = None
                                self._record_source_failure(
                                    source_url,
                                    source,
                                    exc,
                                    duration_seconds=time.monotonic() - started,
                                )
                                self._flush_cache()
                                continue
                            finally:
                                # Include failed context preparations in timing totals.
                                with self._lock:
                                    self._seat_stage_durations.append((
                                        time.time(), "context", time.monotonic() - started,
                                    ))
                            active_context = needed_context
                            self._worker_context_affinity = active_context
                            prepared_generation = getattr(client, "public_session_generation", None)
                            reused_context = reused
                            with self._lock:
                                self._seat_throughput_events.append((time.time(), "context", 0))
                            LOGGER.info(
                                "seat_subject_context_ready term=%s subject=%s reused=%s",
                                term, subject, reused,
                            )
                            # A fresh search may already prove a better ordinary
                            # root in the same context. No additional scheduler turn.
                            if not reused:
                                source_url = self._redirect_routine_root(client, source_url, needed_context)
                                source = self._sources[source_url]
                        # The original remains due; once actually attempted, it may
                        # yield at most one future slot again. No cooldown is created.
                        with self._lock:
                            self._routine_root_bypassed.discard(source_url)
                        failures_before = self._failed_sources
                        successful_before = self._successful_sources
                        page_started = time.monotonic()
                        fast_result = "not_applicable"
                        try:
                            # A viewed stale physical class deserves a direct,
                            # exact-class CA verification before the potentially
                            # huge complete option grid. Do not stamp the whole
                            # source fresh when only one modal was checked.
                            fast_result = self._refresh_viewed_class_fast(client, source_url)
                            if fast_result == "not_applicable":
                                self._refresh_source(client, source_url)
                        except Exception:
                            if reused_context:
                                self._reject_subject_reuse("page_exception")
                            raise
                        finally:
                            # Includes retries, parsing and in-page recovery.
                            with self._lock:
                                self._seat_stage_durations.append((
                                    time.time(),
                                    "viewed_worker" if fast_result != "not_applicable" else "page",
                                    time.monotonic() - page_started,
                                ))
                        generation_changed = (
                            self.subject_session_reuse_enabled
                            and prepared_generation is not None
                            and getattr(client, "public_session_generation", None) != prepared_generation
                        )
                        if reused_context and (
                            self._failed_sources != failures_before
                            or self._worker_context_affinity is None
                            or generation_changed
                            or (fast_result != "verified" and self._successful_sources == successful_before)
                        ):
                            self._reject_subject_reuse("page_not_verified")
                            reused_context = False
                            # Force fresh context even if the next page is in the same subject.
                            self._worker_context_affinity = None
                        if (
                            self._failed_sources != failures_before
                            or self._worker_context_affinity is None
                            or generation_changed
                        ):
                            # Session-reset fallbacks invalidate worker affinity
                            # even when a recovered course page succeeds.
                            active_context = None
                            healthy_session = False
                            self._worker_context_affinity = None
                        else:
                            # Do NOT treat an unverified/unfinished page as a
                            # healthy session for the next subject transition.
                            healthy_session = (
                                fast_result == "verified"
                                or self._successful_sources > successful_before
                            )
                            if self.subject_session_reuse_enabled and (
                                needed_context is None
                                or source.url not in self._reuse_exact_source_urls
                                or set(source.schedule_to_term.values()) != {needed_context[1]}
                            ):
                                healthy_session = False
                        self._flush_cache()
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                self._worker_context_affinity = None
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                LOGGER.exception("seat_refresh_worker_error error=%s: %s", type(exc).__name__, exc)
                if self._stop.wait(15.0):
                    break

    def _record_source_failure(
        self,
        source_url: str,
        source: SeatSource,
        exc: BaseException,
        *,
        duration_seconds: float,
    ) -> None:
        failed_at = time.time()
        failed_at_iso = datetime.fromtimestamp(failed_at, tz=timezone.utc).isoformat()
        course_codes = tuple(source.course_codes) or ("Unknown course",)
        with self._lock:
            existing = self._failure_history.pop(source_url, None)
            occurrences = int(existing.get("occurrences", 0)) + 1 if existing else 1
            first_failed_at = (
                str(existing.get("first_failed_at"))
                if existing and existing.get("first_failed_at")
                else failed_at_iso
            )
            # Different failure categories should not inherit each other's
            # retry streak. An admin manual request still bypasses the cooldown.
            previous_type = str(existing.get("error_type")) if existing else None
            streak = (self._source_failure_streak.get(source_url, 0) + 1
                      if previous_type == type(exc).__name__ else 1)
            self._source_failure_streak[source_url] = streak
            if isinstance(exc, SeatRefreshRecoveryDeferredError):
                delay = SEAT_OPTIONAL_RECOVERY_COOLDOWN_SECONDS
            elif isinstance(exc, (SeatInventoryMismatchError, SeatUnverifiedEmptyGridError)):
                self._inventory_retry_sources.add(source_url)
                # Empty-but-unverified pages also use a long cooldown, preventing
                # repeated expensive recoveries while SDSU's state is inconsistent.
                delay = min(SEAT_INVENTORY_MISMATCH_COOLDOWN_MAX_SECONDS,
                            SEAT_INVENTORY_MISMATCH_COOLDOWN_SECONDS * (2 ** min(streak - 1, 4)))
                if isinstance(exc, SeatInventoryMismatchError):
                    # Only an independently trustworthy grid supplies inventory evidence.
                    self._missing_numbers_by_source[source_url] = set(exc.expected_class_numbers)
                    self._unlisted_numbers_by_source[source_url] = set(exc.observed_class_numbers)
                else:
                    # Older empty-grid patches may have persisted false missing flags.
                    # This response proves neither removal nor a replacement section.
                    self._missing_numbers_by_source.pop(source_url, None)
                    self._unlisted_numbers_by_source.pop(source_url, None)
                self._dirty = True
            else:
                delay = min(SEAT_FAILURE_COOLDOWN_MAX_SECONDS,
                            SEAT_FAILURE_COOLDOWN_SECONDS * (2 ** min(streak - 1, 6)))
            next_retry = failed_at + delay
            self._source_retry_after[source_url] = next_retry
            if (source_url in self._retry_checkpoint_keys
                    and isinstance(exc, (SeatInventoryMismatchError, SeatUnverifiedEmptyGridError))):
                self._retry_checkpoint_failed_at[source_url] = failed_at
            elif self._retry_checkpoint_failed_at.pop(source_url, None) is not None:
                self._dirty = True
            for name in self._source_term_names.get(source_url, ()):
                self._term_failures[name] = self._term_failures.get(name, 0) + 1
            self._record_duration_locked(duration_seconds)
            self._failure_history[source_url] = {
                "course_code": course_codes[0],
                "course_codes": course_codes,
                "source_url": source_url,
                "first_failed_at": first_failed_at,
                "last_failed_at": failed_at_iso,
                "last_failed_timestamp": failed_at,
                "error_type": type(exc).__name__,
                "detail": str(exc),
                "inventory_reason": (
                    exc.reason if isinstance(exc, (SeatInventoryMismatchError, SeatUnverifiedEmptyGridError))
                    else None
                ),
                "empty_recovery_status": (
                    exc.recovery_status if isinstance(exc, SeatUnverifiedEmptyGridError)
                    else None
                ),
                "expected_class_numbers": (
                    list(exc.expected_class_numbers)
                    if isinstance(exc, (SeatInventoryMismatchError, SeatUnverifiedEmptyGridError))
                    else []
                ),
                "observed_class_numbers": (
                    list(exc.observed_class_numbers)
                    if isinstance(exc, (SeatInventoryMismatchError, SeatUnverifiedEmptyGridError))
                    else []
                ),
                "occurrences": occurrences,
                "retry_after_at": datetime.fromtimestamp(next_retry, tz=timezone.utc).isoformat(),
                "last_duration_seconds": round(duration_seconds, 3),
                "resolved": False,
            }
            while len(self._failure_history) > MAX_RETAINED_SEAT_FAILURES:
                self._failure_history.popitem(last=False)
            self._failed_sources += 1
            self._seat_throughput_events.append((failed_at, "failure", 0))
            self._seat_failure_costs.append((time.monotonic(),
                self._failure_cost_category(exc), max(0.0, duration_seconds)))
            self._last_error = f"{type(exc).__name__}: {exc}"
            self._last_refresh_duration_seconds = duration_seconds

        if isinstance(exc, SeatInventoryMismatchError):
            # Known inventory drift should not flood journald with tracebacks.
            LOGGER.warning(
                "seat_inventory_mismatch course=%s term=%s source=%s "
                "occurrences=%s retry_seconds=%.0f reason=%s expected=%s observed=%s",
                exc.course_code, exc.term, source_url, occurrences, delay,
                exc.reason, exc.expected_class_numbers, exc.observed_class_numbers,
            )
        elif isinstance(exc, SeatUnverifiedEmptyGridError):
            LOGGER.warning(
                "seat_empty_grid_unverified course=%s term=%s source=%s "
                "occurrences=%s retry_seconds=%.0f recovery_status=%s expected=%s",
                exc.course_code, exc.term, source_url, occurrences, delay,
                exc.recovery_status, exc.expected_class_numbers,
            )
        else:
            LOGGER.error(
                "seat_refresh_failed course=%s source=%s occurrences=%s duration_seconds=%.2f error=%s: %s",
                ", ".join(course_codes), source_url, occurrences,
                duration_seconds, type(exc).__name__, exc,
                exc_info=(type(exc), exc, exc.__traceback__),
            )

    def _parse_expected_source_page(self, loaded, source: SeatSource):
        """Parse and validate that PeopleSoft returned the expected course grid.

        A stale Fluid component URL can return HTTP 200 with a perfectly renderable
        page that is *not* ``SSR_CRSE_INFO_FL``.  Treat those structural parse
        failures as stale component state so the refresh service can rediscover the
        course-information URL through the stable course wrapper.
        """

        parsed = parse_course_info_page(loaded.html, source_url=loaded.canonical_url)
        if source.course_codes and parsed.course_code not in source.course_codes:
            raise ResultParseError(
                "The course-information page belongs to an unexpected course "
                f"({parsed.course_code!r}; expected one of {source.course_codes!r})."
            )
        expected_schedules = set(source.schedule_to_term)
        returned_schedules = {
            option.class_number.strip()
            for option in parsed.options
            if option.class_number and option.class_number.strip()
        }
        # One PeopleSoft option row can include multiple physical class actions.
        # The ordinary grid parser only emits its first component.
        returned_schedules.update(
            action.class_number for action in find_class_number_actions(loaded.html)
        )
        if expected_schedules and returned_schedules.isdisjoint(expected_schedules):
            # The URL's STRM/term_code is not independent proof: PeopleSoft's
            # parsed term_code comes from the URL query. Require the displayed
            # term and complete grid. An empty grid is meaningful ONLY when the
            # course-option status field explicitly says 'No scheduled classes'.
            term_names = self._source_term_names.get(source.url, ())
            expected_term_codes = set(source.schedule_to_term.values())
            parsed_term_code = getattr(parsed, "term_code", None)
            empty_listing = (
                not returned_schedules
                and not parsed.options
                and _has_explicit_no_scheduled_classes_message(loaded.html)
            )
            visible_different_classes = bool(returned_schedules) and bool(parsed.options)
            safe_inventory_evidence = (
                (visible_different_classes or empty_listing)
                and getattr(parsed, "options_complete", False) is True
                and len(term_names) == 1
                and str(getattr(parsed, "term", "")).strip().casefold()
                    == term_names[0].casefold()
                and len(expected_term_codes) == 1
                and (not parsed_term_code or parsed_term_code in expected_term_codes)
            )
            if safe_inventory_evidence:
                raise SeatInventoryMismatchError(
                    course_code=parsed.course_code,
                    term=term_names[0],
                    expected_class_numbers=expected_schedules,
                    observed_class_numbers=returned_schedules,
                    reason=(
                        "no_scheduled_classes" if empty_listing
                        else "different_class_numbers"
                    ),
                )
            # Empty/ambiguous/incomplete/wrong-term grids still need recovery.
            raise ResultParseError(
                "The course-information page contains none of the expected class numbers."
            )
        return parsed

    def _seat_timed_call(self, stage: str, call: Callable[[], object]):
        """Record phase cost even on failure, without changing client retry rules."""
        started = time.monotonic()
        try:
            return call()
        finally:
            with self._lock:
                self._seat_stage_durations.append((
                    time.time(), stage, max(0.0, time.monotonic() - started),
                ))

    def _check_optional_seat_recovery_budget(
        self, started_monotonic: float | None, stage: str,
    ) -> None:
        """Stop BEFORE a new fallback network call, never mid-response.

        An ordinary successful direct page is still accepted even if it took
        longer than this budget; the safeguard only avoids costly escalation.
        """
        if started_monotonic is None:
            return
        elapsed = time.monotonic() - started_monotonic
        if elapsed < SEAT_OPTIONAL_RECOVERY_BUDGET_SECONDS:
            return
        with self._lock:
            self._seat_throughput_events.append((time.time(), "recovery_deferred", 0))
        raise SeatRefreshRecoveryDeferredError(stage=stage, elapsed_seconds=elapsed)

    def _refresh_linked_component_seats(
        self,
        client: SdsuPeopleSoftSession,
        loaded,
        source: SeatSource,
        *,
        parsed_term_code: str | None,
        cache_rows: dict[tuple[str, str], dict[str, object]],
        updates: dict[tuple[str, str], dict[str, object]],
        refreshed_at: str,
        deadline_monotonic: float | None = None,
        waitlist_modal_numbers: set[str] | None = None,
        requested_only: set[str] | None = None,
        require_course_label: bool = False,
    ) -> None:
        """Read each missing linked class from its own Class Availability modal.

        SDSU renders a whole enrollment option in one HTML row (e.g. Discussion
        1002 + Laboratory 1003). Grid-level seat text can repeat the PRIMARY
        component's 64/70 for both links, so it must not be credited to the lab.
        Only an exact class-number modal with actual seat counts can update the
        secondary component's independent seat timestamp.
        """
        expected_terms = set(source.schedule_to_term.values())
        if len(expected_terms) != 1 or parsed_term_code not in expected_terms:
            return

        visible_numbers = {
            action.class_number for action in find_class_number_actions(loaded.html)
        }
        expected_numbers = set(source.schedule_to_term)
        if requested_only is not None:
            expected_numbers.intersection_update(requested_only)
        # A cache row is not necessarily fresh: waitlisted grid rows without
        # independently verified numeric availability deliberately retain their
        # previous updated_at. Only updates stamped by this refresh are verified.
        grid_verified_numbers = {
            schedule
            for (_term, schedule), update in updates.items()
            if update.get("seat_updated_at") == refreshed_at
        }
        missing = expected_numbers & visible_numbers - grid_verified_numbers
        # Verify primary Waitlist rows whose grid lacks authoritative counts.
        waitlist_modals = (
            (waitlist_modal_numbers or set()) & visible_numbers & expected_numbers
        )
        visible_targets = missing | waitlist_modals

        # One explicitly viewed, missing class can be recovered even if absent
        # from the initial page actions: the session client opens its modal from
        # fresh state and expands option pagination until it finds that class.
        # Preserve the exact-class and CA-tab verification below. Do NOT run
        # these extra lookups on routine background course sweeps.
        with self._lock:
            now = time.time()
            viewed = self._interests.get(source.url, 0.0) > now
            viewed_grace = 2 if viewed else 0

            def candidate_age(number: str) -> float:
                key = (source.schedule_to_term[number], number)
                return _parse_iso_timestamp(
                    self._records.get(key, {}).get("updated_at")
                ) or 0.0

            def viewed_first(number: str) -> tuple[bool, float, str]:
                return (
                    self._viewed_class_expirations.get((source.url, number), 0.0) <= now,
                    candidate_age(number), number,
                )

            visible_candidates = sorted(
                (number for number in visible_targets
                 if self._linked_modal_retry_after.get((source.url, number), 0.0) <= now),
                key=(lambda number: (*viewed_first(number), number not in missing))
                if self._tail_selected_url == source.url and not self._next_selected_was_manual
                else (lambda number: (number not in missing, *viewed_first(number))),
            )
            hidden_candidates = sorted(
                (number for number in expected_numbers - visible_numbers - grid_verified_numbers
                 if self._viewed_class_expirations.get((source.url, number), 0.0) > now
                 and self._linked_modal_retry_after.get((source.url, number), 0.0) <= now),
                key=viewed_first,
            ) if viewed else []

            # Reserve at most ONE of the existing four lookup slots for a viewed
            # hidden section; this cannot increase the max requests per course.
            limit = MAX_LINKED_SEAT_MODAL_LOOKUPS_PER_SOURCE
            candidates = (
                [hidden_candidates[0], *visible_candidates[:limit - 1]]
                if hidden_candidates else visible_candidates[:limit]
            )
        if viewed and (hidden_candidates or visible_candidates):
            # Production filtering can suppress INFO; emit the bounded viewed
            # selection at WARNING so a failed live class can be diagnosed.
            LOGGER.warning(
                "seat_linked_component_plan course=%s visible_targets=%s "
                "hidden_targets=%s selected=%s",
                ", ".join(source.course_codes[:3]), len(visible_candidates),
                len(hidden_candidates), ",".join(candidates),
            )
        for number in candidates:
            # Preserve already-verified primary seats rather than starting another
            # potentially slow class-modal fetch after the optional work budget.
            if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                if viewed_grace > 0:
                    viewed_grace -= 1
                else:
                    with self._lock:
                        self._seat_throughput_events.append((time.time(), "linked_modal_deferred", 0))
                    break
            term_key = source.schedule_to_term[number]
            grid_generation = getattr(client, "public_session_generation", None) if require_course_label else None
            try:
                tab = client.fetch_class_detail_tab_page(
                    loaded.canonical_url, number, "CA"
                )
                live = parse_class_information_page(tab.html)
                if live.class_number != number or live.selected_tab_value != "CA":
                    raise ValueError(
                        "Class Availability modal did not confirm the requested class"
                    )
                if live.seats_available is None or live.seat_capacity is None:
                    raise ValueError(
                        "Class Availability modal omitted individual seat counts"
                    )
                if (
                    live.status is SeatStatus.WAITLIST
                    and (getattr(live, "waitlist_available", None) is None
                         or getattr(live, "waitlist_capacity", None) is None)
                ):
                    raise ValueError(
                        "Class Availability modal omitted verified waitlist counts"
                    )
                if require_course_label:
                    # The full-grid path independently checks course identity;
                    # the fast exact-modal path must obtain it from the modal.
                    # No label or a different course must NOT mark seats fresh.
                    course_label = str(getattr(live, "course_label", None) or "").strip().upper()
                    if not course_label or not any(
                        course_label == code.upper() or course_label.startswith(code.upper() + " ")
                        for code in source.course_codes
                    ):
                        raise ValueError("Class modal omitted/mismatched course identity")
            except Exception as exc:  # noqa: BLE001 - one lab cannot block other seats
                with self._lock:
                    # Per-class cooldown: repeated unverified modals must not
                    # starve other linked components of their four lookup slots.
                    self._linked_modal_retry_after[(source.url, number)] = time.time() + 600.0
                LOGGER.warning(
                    "seat_linked_component_modal_failed course=%s class=%s "
                    "error=%s: %s",
                    ", ".join(source.course_codes[:3]),
                    number,
                    type(exc).__name__,
                    exc,
                )
                continue

            with self._lock:
                self._linked_modal_retry_after.pop((source.url, number), None)
            # Open seats win over a delayed Waitlist/Closed status, just as they
            # do for ordinary option rows. Unknown status does not override data.
            if live.seats_available > 0:
                status = SeatStatus.OPEN
            elif live.status is not SeatStatus.UNKNOWN:
                status = live.status
            else:
                current = self.repository.seat_snapshot((number,)).get(
                    (term_key, number)
                )
                status = current.seat_status if current is not None else SeatStatus.UNKNOWN

            enrolled = live.seats_enrolled
            if enrolled is None:
                enrolled = max(live.seat_capacity - live.seats_available, 0)
            key = (term_key, number)
            waitlist_fields = {
                name: getattr(live, name)
                for name in ("waitlist_available", "waitlist_capacity", "waitlist_total")
                if getattr(live, name, None) is not None
            }
            updates[key] = {
                **waitlist_fields,
                "seat_status": status,
                "seats_available": live.seats_available,
                "seat_capacity": live.seat_capacity,
                "seats_enrolled": enrolled,
                "seat_updated_at": refreshed_at,
            }
            cache_rows[key] = {
                **waitlist_fields,
                "term": term_key,
                "schedule_number": number,
                "seat_status": status.value,
                "seats_available": live.seats_available,
                "seat_capacity": live.seat_capacity,
                "seats_enrolled": enrolled,
                "updated_at": refreshed_at,
                "source_url": source.url,
            }

            # Only a successful exact viewed-class modal may harvest siblings.
            # The snapshot is from its own course GET (including any tab recovery),
            # not a saved response or the grid from a different modal.
            if (require_course_label and requested_only == {number}
                    and isinstance(grid_generation, int)
                    and getattr(client, "public_session_generation", None) == grid_generation):
                sibling_updates, sibling_rows = self._viewed_grid_siblings(
                    source, number, getattr(tab, "course_grid_snapshot", None), refreshed_at,
                )
                updates.update(sibling_updates)
                cache_rows.update(sibling_rows)

    def _viewed_grid_siblings(self, source, target, snapshot, refreshed_at):
        """Optional local-only sibling updates; never infer a full-course success.

        Require the same complete, all-direct identity proof as narrow recovery.
        Only ordinary open/closed numeric rows, never linked or waitlist estimates.
        The exact viewed class remains authoritative from its CA modal.
        """
        try:
            if snapshot is None or source.url in self._inventory_retry_sources:
                return {}, {}
            identity = self._narrow_empty_identity(source.url, source)
            if identity is None:
                return {}, {}
            parsed = self._parse_expected_source_page(snapshot, source)
            if not self._narrow_empty_grid_verified(snapshot, parsed, source, identity):
                return {}, {}
            numbers = [str(option.class_number).strip() for option in parsed.options]
            if len(numbers) != len(set(numbers)) or target not in numbers:
                return {}, {}
            # Do not accept an optional sibling when the grid already became old
            # during the exact-class modal operation. Never extend timestamps.
            captured = _parse_iso_timestamp(refreshed_at)
            now = time.time()
            if captured is None or not 0 <= now - captured <= 30:
                return {}, {}
            rows, updates = {}, {}
            candidates = []
            with self._lock:
                for option, number in zip(parsed.options, numbers):
                    if number == target:
                        continue
                    key = (source.schedule_to_term[number], number)
                    age = _parse_iso_timestamp(self._records.get(key, {}).get("updated_at")) or 0.0
                    if age >= now - self.stale_after_seconds:
                        continue
                    available, capacity, enrolled = option.open_seats, option.seat_capacity, option.seats_enrolled
                    if (any(type(value) is not int for value in (available, capacity, enrolled))
                            or min(available, capacity, enrolled) < 0 or capacity <= 0
                            or available + enrolled != capacity
                            or option.status is not (SeatStatus.OPEN if available > 0 else SeatStatus.CLOSED)
                            or any(getattr(option, name, None) is not None
                                   for name in ("waitlist_available", "waitlist_capacity", "waitlist_total"))):
                        continue
                    candidates.append((age, number, key, option))
                # Bounded optional local work, oldest verified timestamps first.
                for _, number, key, option in sorted(candidates, key=lambda item: item[:2])[:20]:
                    updates[key] = {
                        "seat_status": option.status,
                        "seats_available": option.open_seats,
                        "seat_capacity": option.seat_capacity,
                        "seats_enrolled": option.seats_enrolled,
                        "seat_updated_at": refreshed_at,
                    }
                    rows[key] = {
                        "term": key[0], "schedule_number": number,
                        "seat_status": option.status.value,
                        "seats_available": option.open_seats,
                        "seat_capacity": option.seat_capacity,
                        "seats_enrolled": option.seats_enrolled,
                        "updated_at": refreshed_at, "source_url": source.url,
                    }
            return updates, rows
        except Exception:
            # Optional evidence cannot block a valid viewed modal, change review
            # flags or create new recovery work.
            return {}, {}

    def _refresh_viewed_class_fast(
        self, client: SdsuPeopleSoftSession, source_url: str,
    ) -> str:
        """Refresh ONE explicitly viewed stale class without a full course sweep.

        Runs only inside the existing, single session worker AFTER verified
        subject-context preparation. The same CA modal verifier, strict class
        identity check, and waitlist numeric checks used for linked sections
        are reused. A successful modal updates only that physical class; it
        does not assert that the whole source/option grid is fresh.
        """
        # Admin-queued work intentionally requests a COMPLETE source refresh;
        # never downgrade that operation to a single-class fast path.
        if self._next_selected_was_manual:
            return "not_applicable"
        source = self._sources[source_url]
        context = self._seat_source_context(source)
        if context is None or set(source.schedule_to_term.values()) != {context[1]}:
            return "not_applicable"
        now = time.time()
        with self._lock:
            viewed_candidates: list[tuple[float, str]] = []
            for number, term_code in source.schedule_to_term.items():
                if self._viewed_class_expirations.get((source_url, number), 0.0) <= now:
                    continue
                if self._linked_modal_retry_after.get((source_url, number), 0.0) > now:
                    continue
                age = _parse_iso_timestamp(
                    self._records.get((term_code, number), {}).get("updated_at")
                ) or 0.0
                if age >= now - self.stale_after_seconds:
                    continue
                viewed_candidates.append((age, number))
            if not viewed_candidates:
                return "not_applicable"
            _, target = min(viewed_candidates)
            self._source_last_attempt[source_url] = now
            self._last_attempt_at = now
            self._last_source = source_url
            self._last_course = ", ".join(source.course_codes[:3])
            for term_name in self._source_term_names.get(source_url, ()):
                self._term_attempts[term_name] = self._term_attempts.get(term_name, 0) + 1

        # The class modal loader starts with a fresh GET of this SAME source
        # URL and expands only if the exact class is not initially visible.
        # It does not need to fetch every enrollment option first.
        cache_rows: dict[tuple[str, str], dict[str, object]] = {}
        updates: dict[tuple[str, str], dict[str, object]] = {}
        started = time.monotonic()
        LOGGER.warning(
            "seat_viewed_class_refresh_selected course=%s class=%s term_code=%s",
            ", ".join(source.course_codes[:3]), target, context[1],
        )
        effective_url = self._resolved_url_by_source.get(source_url, source_url)
        self._seat_timed_call(
            "viewed_modal",
            lambda: self._refresh_linked_component_seats(
                client, SimpleNamespace(html="", canonical_url=effective_url),
                source, parsed_term_code=context[1],
                cache_rows=cache_rows, updates=updates,
                refreshed_at=_utc_now(), requested_only={target},
                require_course_label=True,
            ),
        )
        target_key = (source.schedule_to_term[target], target)
        if target_key not in cache_rows or (
            "seat_updated_at" not in updates.get(target_key, {})
        ):
            with self._lock:
                self._seat_throughput_events.append((time.time(), "viewed_unverified", 0))
                self._last_refresh_duration_seconds = time.monotonic() - started
            # A modal failure may have invalidated opaque PeopleSoft POST state.
            # Do not retry another expensive path against that state immediately.
            self._worker_context_affinity = None
            LOGGER.warning(
                "seat_viewed_class_refresh_unverified course=%s class=%s",
                ", ".join(source.course_codes[:3]), target,
            )
            return "unverified"

        self.repository.apply_seat_updates(updates)
        completed = time.time()
        with self._lock:
            self._records.update(cache_rows)
            self._update_freshness_index_locked(cache_rows)
            self._source_last_viewed_verified[source_url] = completed
            self._last_success_at = completed
            self._last_error = None
            self._last_sections_updated = len(cache_rows)
            self._last_refresh_duration_seconds = time.monotonic() - started
            self._record_duration_locked(self._last_refresh_duration_seconds)
            self._seat_throughput_events.append(
                (completed, "viewed_verified", len(cache_rows))
            )
            if len(cache_rows) > 1:
                self._seat_throughput_events.append((completed, "viewed_grid_harvest", len(cache_rows) - 1))
            self._dirty = True
        LOGGER.warning(
            "seat_viewed_class_refresh_verified course=%s class=%s term_code=%s "
            "duration_seconds=%.2f",
            ", ".join(source.course_codes[:3]), target, context[1],
            time.monotonic() - started,
        )
        return "verified"

    @staticmethod
    def _empty_grid_offering_candidates(result, source: SeatSource):
        """Same offering selector for legacy recovery and negative precheck."""
        query = parse_qs(urlparse(source.recovery_detail_url).query)
        expected_id = (query.get("CRSE_ID") or [""])[0]
        expected_offer = (query.get("CRSE_OFFER_NBR") or [""])[0]
        expected_career = (query.get("ACAD_CAREER") or [""])[0]
        if not expected_id or not expected_offer:
            return None
        return [
            hit for hit in result.courses
            if hit.course_code == source.course_codes[0]
            and hit.term == source.recovery_term
            and hit.term_code == source.recovery_term_code
            and hit.subject == source.recovery_subject
            and str(hit.crse_id or "") == expected_id
            and str(hit.crse_offer_nbr or "") == expected_offer
            and (not expected_career or not hit.acad_career
                 or str(hit.acad_career) == expected_career)
            and hit.detail_url
            and (hit.section_count is None or hit.section_count > 0)
        ]

    def _recent_empty_grid_precheck(self, client, source_url, source):
        """Negative hint ONLY: no seat writes, missing flags or new requests.

        Only routine work can defer optional recovery. An inconclusive hint
        keeps the original recovery path. The stored search is never used
        to fetch a detail URL or establish a healthy PeopleSoft session.
        """
        with self._lock:
            now_wall = time.time()
            if (self._next_selected_was_manual
                    or self._interests.get(source_url, 0.0) > now_wall
                    or self._saved_interests.get(source_url, 0.0) > now_wall):
                return None
        snapshot = self._recent_fresh_subject
        if snapshot is None:
            return None
        owner, context, generation, captured, pages = snapshot
        age = time.monotonic() - captured
        if (owner is not client or not isinstance(generation, int)
                or getattr(client, "public_session_generation", None) != generation
                or not 0 <= age <= SEAT_EMPTY_GRID_PRECHECK_MAX_AGE_SECONDS
                or context != self._worker_context_affinity
                or context != self._seat_source_context(source)
                or source_url not in self._reuse_exact_source_urls):
            return None
        try:
            term, strm, subject = context
            if (pages.term, pages.term_code, pages.subject) != context:
                return None
            if pages.exact_facet_applied is not True or pages.verified_absent:
                return None
            result = self._recent_subject_parse(snapshot)
            if result is None:
                return None
            if (result.term, result.term_code, result.subject) != context:
                return None
            # Requested term metadata alone is not independent evidence.
            if not any(
                hit.subject == subject and hit.term_code == strm and hit.detail_url
                and parse_qs(urlparse(hit.detail_url).query, keep_blank_values=True).get("STRM") == [strm]
                for hit in result.courses
            ):
                return None
            if result.complete is False and result.filtered_result_cap_warning is True:
                return "recent_subject_capped"
            if result.complete is not True:
                return None
            candidates = self._empty_grid_offering_candidates(result, source)
            if candidates is not None and len(candidates) != 1:
                return "recent_subject_offering_not_unique_or_missing"
        except Exception:
            # Diagnostics / optional negative evidence must not break recovery.
            return None
        return None

    def _empty_grid_precheck_status_locked(self):
        counts = {reason: sum(kind == "empty_precheck_" + reason
                              for _, kind, _ in self._seat_throughput_events)
                  for reason in ("recent_subject_capped", "recent_subject_offering_not_unique_or_missing")}
        return {"schema_version": 1, "max_search_age_seconds": SEAT_EMPTY_GRID_PRECHECK_MAX_AGE_SECONDS,
                "deferred_last_300s": sum(counts.values()), "reasons": counts}

    @staticmethod
    def _narrow_url_identity(url, component):
        """Independent, exact identity from the returned public URL, not request metadata."""
        try:
            parts = urlparse(url)
            if (parts.scheme != 'https' or parts.netloc != 'cmsweb.cms.sdsu.edu'
                    or not parts.path.upper().endswith(component)):
                return None
            query = parse_qs(parts.query, keep_blank_values=True)
            fields = ('STRM', 'CRSE_ID', 'CRSE_OFFER_NBR', 'ACAD_CAREER')
            values = tuple(query.get(key, []) for key in fields)
            if any(len(value) != 1 or not value[0] for value in values):
                return None
            return tuple(value[0] for value in values)
        except (TypeError, ValueError, AttributeError):
            return None

    def _narrow_empty_identity(self, source_url, source):
        if source_url not in self._reuse_exact_source_urls or source.url != source_url:
            return None
        if len(source.course_codes) != 1 or not source.schedule_to_term:
            return None
        code = source.course_codes[0]
        if (not source.recovery_subject or not code.startswith(source.recovery_subject + ' ')
                or len(code) > 32 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 &-' for c in code)):
            return None
        identity = self._narrow_url_identity(source.recovery_detail_url, 'SSR_CS_WRAP_FL.GBL')
        if (identity is None or identity[0] != source.recovery_term_code
                or set(source.schedule_to_term.values()) != {identity[0]}
                or self._narrow_url_identity(source_url, 'SSR_CRSE_INFO_FL.GBL') != identity):
            return None
        return identity

    def _narrow_empty_hit(self, pages, result, source, identity):
        context = (source.recovery_term, source.recovery_term_code, source.recovery_subject)
        if (pages.verified_absent or result.complete is not True
                or getattr(result, 'filtered_result_cap_warning', False) is not False
                or (pages.term, pages.term_code, pages.subject) != context
                or (result.term, result.term_code, result.subject) != context
                or not result.courses):
            return None
        if pages.exact_facet_applied is not True and any(hit.subject != context[2] for hit in result.courses):
            return None
        candidates = [hit for hit in result.courses
                      if hit.course_code == source.course_codes[0]
                      and (hit.term, hit.term_code, hit.subject) == context
                      and str(hit.crse_id or '') == identity[1]
                      and str(hit.crse_offer_nbr or '') == identity[2]]
        if len(candidates) != 1:
            return None
        hit = candidates[0]
        if (str(hit.acad_career or '') != identity[3]
                or not isinstance(hit.section_count, int) or hit.section_count <= 0
                or self._narrow_url_identity(hit.detail_url, 'SSR_CS_WRAP_FL.GBL') != identity):
            return None
        return hit.detail_url

    def _narrow_empty_grid_verified(self, loaded, parsed, source, identity):
        if (self._narrow_url_identity(loaded.canonical_url, 'SSR_CRSE_INFO_FL.GBL') != identity
                or parsed.course_code != source.course_codes[0]
                or parsed.term.strip().casefold() != source.recovery_term.casefold()
                or parsed.term_code != identity[0] or parsed.options_complete is not True):
            return False
        # Require all expected physical numbers, no unexpected numbers. For this
        # pilot also require every class to be a directly parsed option, not just
        # a linked modal action. Never create disappearance evidence here.
        observed = {str(option.class_number).strip() for option in parsed.options if option.class_number}
        linked = {action.class_number for action in find_class_number_actions(loaded.html)}
        return observed == set(source.schedule_to_term) and linked <= observed

    def _narrow_empty_status_locked(self):
        kinds = ('attempt', 'grid_verified', 'unverified')
        return {'schema_version': 1, 'capped_only': True,
                **{kind + '_last_300s': sum(event == 'narrow_empty_' + kind
                                             for _, event, _ in self._seat_throughput_events)
                   for kind in kinds}}


    def _recover_explicit_empty_grid(
        self, client: SdsuPeopleSoftSession, source_url: str, source: SeatSource,
        *, refresh_started_monotonic: float | None = None,
    ):
        """Try fresh exact-subject discovery once, without trusting an empty URL.

        Only a unique hit for the recorded course offering and a matching,
        complete detail grid can refresh seats. A missing/ambiguous result is
        *unverified*, never a reason to mark stored sections removed.
        """
        course_code = source.course_codes[0] if source.course_codes else "Unknown course"
        term = source.recovery_term or (self._source_term_names.get(source_url, ("",))[0])
        expected = set(source.schedule_to_term)

        def unverified(status: str) -> SeatUnverifiedEmptyGridError:
            return SeatUnverifiedEmptyGridError(
                course_code=course_code, term=term,
                expected_class_numbers=expected, recovery_status=status,
            )

        if (
            len(source.course_codes) != 1 or not source.recovery_detail_url
            or not source.recovery_subject or not source.recovery_term
            or not source.recovery_term_code
        ):
            raise unverified("missing_recovery_metadata")
        if self._source_term_names.get(source_url) != (source.recovery_term,):
            raise unverified("ambiguous_source_term")

        # A source-level 30m+ cooldown and this global guard bound costs even
        # when thousands of saved URLs return misleading empty course grids.
        with self._lock:
            now = time.monotonic()
            if (now - self._last_empty_recovery_attempt_monotonic
                    < SEAT_EMPTY_GRID_RECOVERY_GLOBAL_INTERVAL_SECONDS):
                raise unverified("global_rate_limit")

        precheck = self._recent_empty_grid_precheck(client, source_url, source)
        narrow_identity = (self._narrow_empty_identity(source_url, source)
                           if precheck == "recent_subject_capped" else None)
        narrow = narrow_identity is not None
        if precheck is not None and not narrow:
            with self._lock:
                self._seat_throughput_events.append((time.time(), "empty_precheck_" + precheck, 0))
            raise unverified(precheck)
        # Only actual optional recovery consumes the existing global interval.
        with self._lock:
            now = time.monotonic()
            if (now - self._last_empty_recovery_attempt_monotonic
                    < SEAT_EMPTY_GRID_RECOVERY_GLOBAL_INTERVAL_SECONDS):
                raise unverified("global_rate_limit")
            self._last_empty_recovery_attempt_monotonic = now

        narrow_started = False
        narrow_verified = False
        try:
            self._check_optional_seat_recovery_budget(
                refresh_started_monotonic, "empty_grid_subject_recovery",
            )
            # Rehydration resets cookies/server component state, so the worker's
            # previous context must not remain a valid affinity hint.
            self._worker_context_affinity = None
            if narrow:
                with self._lock:
                    self._seat_throughput_events.append((time.time(), "narrow_empty_attempt", 0))
                narrow_started = True
                self._recent_fresh_subject = None
                self._recent_subject_parse_cache = None
            pages = self._seat_timed_call(
                "empty_narrow_subject" if narrow else "empty_subject",
                lambda: client.rehydrate_subject_context(
                    term=source.recovery_term,
                    term_code=source.recovery_term_code,
                    subject=source.recovery_subject,
                    **({"course_search_text": course_code, "mark_success": False} if narrow else {}),
                ),
            )
            narrow_generation = getattr(client, "public_session_generation", None) if narrow else None
            result = client.parse_subject_pages(pages)
            if (
                not result.complete or result.term != source.recovery_term
                or result.term_code != source.recovery_term_code
                or result.subject != source.recovery_subject
            ):
                raise unverified("incomplete_or_wrong_subject_search")

            if narrow:
                fresh_detail_url = self._narrow_empty_hit(pages, result, source, narrow_identity)
                if not fresh_detail_url or not isinstance(narrow_generation, int):
                    raise unverified("narrow_search_not_verified")
            else:
                candidates = self._empty_grid_offering_candidates(result, source)
                if candidates is None:
                    raise unverified("missing_course_identity")
                if len(candidates) != 1:
                    raise unverified("course_offering_not_unique_or_missing")
                fresh_detail_url = candidates[0].detail_url
            fresh_parts = urlparse(fresh_detail_url)
            fresh_host = (fresh_parts.hostname or "").casefold()
            if not (
                fresh_parts.scheme.casefold() == "https"
                and (fresh_host == "sdsu.edu" or fresh_host.endswith(".sdsu.edu"))
                and "SSR_CS_WRAP_FL.GBL" in fresh_parts.path.upper()
            ):
                raise unverified("unsafe_fresh_detail_url")
            self._check_optional_seat_recovery_budget(
                refresh_started_monotonic, "empty_grid_detail_recovery",
            )
            detail = self._seat_timed_call(
                "empty_narrow_detail" if narrow else "empty_detail",
                lambda: client.fetch_detail_pages(fresh_detail_url),
            )
            loaded = type(
                "RecoveredCourseInfoPage", (),
                {
                    "html": detail.course_info_html,
                    "canonical_url": detail.course_info_url,
                    "expansion_count": detail.course_info_expansion_count,
                },
            )()
            if narrow and (getattr(client, "public_session_generation", None) != narrow_generation
                           or self._narrow_url_identity(loaded.canonical_url, "SSR_CRSE_INFO_FL.GBL") != narrow_identity):
                raise unverified("narrow_grid_not_verified")
            try:
                parsed = self._parse_expected_source_page(loaded, source)
            except SeatInventoryMismatchError as exc:
                if narrow:
                    raise unverified("narrow_grid_not_verified") from exc
                if exc.reason == "no_scheduled_classes":
                    raise unverified("fresh_detail_still_empty") from exc
                raise
            if (
                parsed.course_code != course_code
                or parsed.term.strip().casefold() != source.recovery_term.casefold()
                or parsed.term_code != source.recovery_term_code
                or parsed.options_complete is not True
                or not any(
                    str(option.class_number).strip() in expected
                    for option in parsed.options
                )
            ):
                raise unverified("fresh_detail_not_verified")

            if narrow and not self._narrow_empty_grid_verified(loaded, parsed, source, narrow_identity):
                raise unverified("narrow_grid_not_verified")
            if not is_course_info_url(detail.course_info_url):
                raise unverified("invalid_recovered_info_url")
            with self._lock:
                self._resolved_url_by_source[source_url] = detail.course_info_url
                self._empty_grid_recovery_successes += 1
                self._dirty = True
            LOGGER.info(
                "seat_empty_grid_recovered course=%s term=%s source=%s "
                "matched_options=%s",
                course_code, term, source_url,
                sum(str(option.class_number).strip() in expected for option in parsed.options),
            )
            narrow_verified = narrow
            return loaded, parsed
        except SeatRefreshRecoveryDeferredError as exc:
            raise unverified("recovery_budget_exceeded") from exc
        except (SeatUnverifiedEmptyGridError, SeatInventoryMismatchError):
            raise
        except Exception as exc:
            # Fail closed on PeopleSoft timeouts/parse faults; preserve seats.
            raise unverified("fresh_recovery_failed") from exc
        finally:
            if narrow_started:
                with self._lock:
                    event = "narrow_empty_grid_verified" if narrow_verified else "narrow_empty_unverified"
                    self._seat_throughput_events.append((time.time(), event, 0))

    def _refresh_source(self, client: SdsuPeopleSoftSession, source_url: str) -> None:
        source = self._sources[source_url]
        started_monotonic = time.monotonic()
        attempted_at = time.time()
        with self._lock:
            self._last_attempt_at = attempted_at
            self._source_last_attempt[source_url] = attempted_at
            self._last_source = source_url
            self._last_course = ", ".join(source.course_codes[:3])
            for name in self._source_term_names.get(source_url, ()):
                self._term_attempts[name] = self._term_attempts.get(name, 0) + 1

        try:
            effective_url = self._resolved_url_by_source.get(source_url, source_url)
            direct_error: BaseException | None = None
            try:
                loaded = self._seat_timed_call(
                    "direct", lambda: client.fetch_course_info_page(effective_url),
                )
                parsed = self._parse_expected_source_page(loaded, source)
            except SeatInventoryMismatchError as exc:
                if exc.reason != "no_scheduled_classes":
                    # Visible *different* class numbers remain genuine review evidence.
                    raise
                loaded, parsed = self._recover_explicit_empty_grid(
                    client, source_url, source,
                    refresh_started_monotonic=started_monotonic,
                )
            except (PeopleSoftSessionError, ResultParseError, CourseOptionPaginationError) as exc:
                direct_error = exc
                # When the direct call already consumed the budget, defer the
                # entire fallback and let the worker refresh another course.
                self._check_optional_seat_recovery_budget(
                    started_monotonic, "session_retry",
                )
                self._worker_context_affinity = None
                self._seat_timed_call("session_reset", client.reset_public_session)
                self._check_optional_seat_recovery_budget(
                    started_monotonic, "session_bootstrap",
                )
                self._seat_timed_call("bootstrap", client.bootstrap)
                self._check_optional_seat_recovery_budget(
                    started_monotonic, "course_retry",
                )
                try:
                    loaded = self._seat_timed_call(
                        "retry", lambda: client.fetch_course_info_page(effective_url),
                    )
                    parsed = self._parse_expected_source_page(loaded, source)
                except SeatInventoryMismatchError as exc:
                    if exc.reason != "no_scheduled_classes":
                        raise
                    loaded, parsed = self._recover_explicit_empty_grid(
                        client, source_url, source,
                        refresh_started_monotonic=started_monotonic,
                    )
                except (PeopleSoftSessionError, ResultParseError, CourseOptionPaginationError):
                    if source.recovery_detail_url is None:
                        raise direct_error
                    if (
                        source.recovery_subject
                        and source.recovery_term
                        and source.recovery_term_code
                    ):
                        self._check_optional_seat_recovery_budget(
                            started_monotonic, "subject_recovery",
                        )
                        # A canonical detail URL is not enough in a brand-new Fluid
                        # session.  Rebuild the same exact-subject search state that the
                        # production deep scraper uses when resuming persisted detail
                        # URLs, then follow the wrapper/grouplet chain only as far as
                        # Course Information.
                        self._worker_context_affinity = None
                        self._seat_timed_call(
                            "subject_recovery", lambda: client.rehydrate_subject_context(
                                term=source.recovery_term,
                                term_code=source.recovery_term_code,
                                subject=source.recovery_subject,
                            ),
                        )
                    self._check_optional_seat_recovery_budget(
                        started_monotonic, "detail_recovery",
                    )
                    recovered = self._seat_timed_call(
                        "detail_recovery", lambda: client.fetch_detail_pages(source.recovery_detail_url),
                    )
                    loaded = type(
                        "RecoveredCourseInfoPage",
                        (),
                        {
                            "html": recovered.course_info_html,
                            "canonical_url": recovered.course_info_url,
                            "expansion_count": recovered.course_info_expansion_count,
                        },
                    )()
                    parsed = self._parse_expected_source_page(loaded, source)
                    with self._lock:
                        self._resolved_url_by_source[source_url] = recovered.course_info_url
                        self._dirty = True
            updates: dict[tuple[str, str], dict[str, object]] = {}
            cache_rows: dict[tuple[str, str], dict[str, object]] = {}
            instructor_updates: dict[tuple[str, str], str] = {}
            instructor_cache_rows: dict[tuple[str, str], dict[str, object]] = {}
            current_sections = self.repository.seat_snapshot(tuple(source.schedule_to_term))
            observed_numbers = {
                str(option.class_number).strip()
                for option in parsed.options
                if getattr(option, "class_number", None)
            }
            expected_numbers = set(source.schedule_to_term)
            expected_terms = set(source.schedule_to_term.values())
            # A partially paginated or wrong-term response can NEVER provide
            # disappearance evidence. An intersection proves this is at least
            # the course grid we expected (not an unrelated PeopleSoft page).
            trustworthy_grid = (
                getattr(parsed, "options_complete", False) is True
                and len(expected_terms) == 1
                and getattr(parsed, "term_code", None) in expected_terms
                and bool(observed_numbers & expected_numbers)
            )
            refreshed_at = _utc_now()
            for option in parsed.options:
                class_number = option.class_number.strip()
                if not class_number:
                    continue
                term_key = source.schedule_to_term.get(class_number)
                if term_key is None:
                    continue
                key = (term_key, class_number)
                current = current_sections.get(key)
                refreshed_instructor = clean_live_instructor_name(option.instructor)
                if (
                    current is not None
                    and is_placeholder_instructor(current.instructor)
                    and not is_placeholder_instructor(refreshed_instructor)
                ):
                    instructor_updates[key] = refreshed_instructor
                    instructor_cache_rows[key] = {
                        "term": term_key,
                        "schedule_number": class_number,
                        "instructor": refreshed_instructor,
                        "updated_at": refreshed_at,
                        "source_url": source_url,
                    }
                if (
                    option.status is SeatStatus.UNKNOWN
                    and option.open_seats is None
                    and option.seat_capacity is None
                    and option.seats_enrolled is None
                ):
                    continue
                # Open seats are authoritative for the transition users care about
                # most. PeopleSoft can briefly leave an old Waitlist/Closed label in
                # the row while simultaneously reporting newly available seats.
                # Never leave ClassCatalog showing Waitlist when SDSU says seats are
                # available.
                refreshed_status = (
                    SeatStatus.OPEN
                    if option.open_seats is not None and option.open_seats > 0
                    else option.status
                )
                waitlist_fields = {
                    name: getattr(option, name)
                    for name in ("waitlist_available", "waitlist_capacity", "waitlist_total")
                    if getattr(option, name, None) is not None
                }
                if refreshed_status is SeatStatus.WAITLIST and not (
                    "waitlist_available" in waitlist_fields
                    and "waitlist_capacity" in waitlist_fields
                ):
                    # Grid status can identify Waitlist but cannot verify its
                    # numerical capacity. Update the status without falsely
                    # refreshing its timestamp; the exact-class modal follows.
                    old = self._records.get(key, {})
                    updates[key] = {
                        "seat_status": refreshed_status,
                        "seats_available": option.open_seats,
                        "seat_capacity": option.seat_capacity,
                        "seats_enrolled": option.seats_enrolled,
                    }
                    cache_rows[key] = {
                        "term": term_key,
                        "schedule_number": class_number,
                        "seat_status": refreshed_status.value,
                        "seats_available": option.open_seats,
                        "seat_capacity": option.seat_capacity,
                        "seats_enrolled": option.seats_enrolled,
                        "updated_at": old.get("updated_at"),
                        "source_url": source_url,
                        **{
                            name: old[name]
                            for name in ("waitlist_available", "waitlist_capacity", "waitlist_total")
                            if old.get(name) is not None
                        },
                    }
                    continue
                update = {
                    **waitlist_fields,
                    "seat_status": refreshed_status,
                    "seats_available": option.open_seats,
                    "seat_capacity": option.seat_capacity,
                    "seats_enrolled": option.seats_enrolled,
                    "seat_updated_at": refreshed_at,
                }
                updates[key] = update
                cache_rows[key] = {
                    **waitlist_fields,
                    "term": term_key,
                    "schedule_number": class_number,
                    "seat_status": refreshed_status.value,
                    "seats_available": option.open_seats,
                    "seat_capacity": option.seat_capacity,
                    "seats_enrolled": option.seats_enrolled,
                    "updated_at": refreshed_at,
                    "source_url": source_url,
                }

            # Recover physical secondary components omitted by the option-row parser.
            self._seat_timed_call(
                "linked_modals", lambda: self._refresh_linked_component_seats(
                    client, loaded, source,
                    parsed_term_code=getattr(parsed, "term_code", None),
                    waitlist_modal_numbers={
                        option.class_number.strip()
                        for option in parsed.options
                        if getattr(option, "class_number", None)
                        and option.status is SeatStatus.WAITLIST
                        and not (option.open_seats is not None and option.open_seats > 0)
                        and (getattr(option, "waitlist_available", None) is None
                             or getattr(option, "waitlist_capacity", None) is None)
                    },
                    cache_rows=cache_rows,
                    updates=updates,
                    refreshed_at=refreshed_at,
                    deadline_monotonic=(
                        started_monotonic + SEAT_OPTIONAL_RECOVERY_BUDGET_SECONDS
                    ),
                ),
            )
            changed_instructors = self.repository.apply_instructor_updates(instructor_updates)
            if changed_instructors:
                with self._lock:
                    self._instructor_records.update(instructor_cache_rows)
                try:
                    write_instructor_cache(self._instructor_records, self.instructor_cache_path)
                except OSError as exc:
                    LOGGER.warning("instructor_cache_write_failed error=%s", exc)
            changed = self.repository.apply_seat_updates(updates)
            completed_at = time.time()
            with self._lock:
                if trustworthy_grid:
                    # Actions prove the class is still listed even when the
                    # one-component-per-row parser omits a linked lab.
                    listed_numbers = observed_numbers | {
                        action.class_number
                        for action in find_class_number_actions(loaded.html)
                    }
                    missing = expected_numbers - listed_numbers
                    unlisted = observed_numbers - expected_numbers
                    if missing:
                        self._missing_numbers_by_source[source_url] = missing
                    else:
                        self._missing_numbers_by_source.pop(source_url, None)
                    if unlisted:
                        self._unlisted_numbers_by_source[source_url] = unlisted
                    else:
                        self._unlisted_numbers_by_source.pop(source_url, None)
                    self._dirty = True
                self._record_tail_recovery_locked(source_url, cache_rows, updates, refreshed_at, completed_at)
                self._records.update(cache_rows)
                self._update_freshness_index_locked(cache_rows)
                self._source_last_success[source_url] = completed_at
                self._source_retry_after.pop(source_url, None)
                if self._retry_checkpoint_failed_at.pop(source_url, None) is not None:
                    self._dirty = True
                self._source_failure_streak.pop(source_url, None)
                self._inventory_retry_sources.discard(source_url)
                self._successful_since_start.add(source_url)
                for name in self._source_term_names.get(source_url, ()):
                    self._term_successes[name] = self._term_successes.get(name, 0) + 1
                retained_failure = self._failure_history.get(source_url)
                if retained_failure is not None:
                    retained_failure["resolved"] = True
                self._last_success_at = completed_at
                self._last_error = None
                self._last_sections_updated = len(cache_rows)
                self._last_instructor_updates = changed_instructors
                self._successful_sources += 1
                self._seat_throughput_events.append((completed_at, "success", len(cache_rows)))
                self._requests_completed += 1 + loaded.expansion_count
                self._cycle_seen.add(source_url)
                if len(self._cycle_seen) >= len(self._sources):
                    self._last_full_cycle_at = completed_at
                    self._cycle_seen.clear()
                self._dirty = self._dirty or bool(cache_rows)
                self._last_refresh_duration_seconds = time.monotonic() - started_monotonic
                self._record_duration_locked(self._last_refresh_duration_seconds)
            if time.monotonic() - started_monotonic >= SLOW_SEAT_REFRESH_SECONDS:
                LOGGER.warning("slow_seat_refresh course=%s duration_seconds=%.2f",
                               ", ".join(source.course_codes[:3]),
                               time.monotonic() - started_monotonic)
            _ = changed
        except Exception as exc:  # noqa: BLE001 - one failed course must not stop the rolling queue
            self._record_source_failure(
                source_url,
                source,
                exc,
                duration_seconds=time.monotonic() - started_monotonic,
            )

    @staticmethod
    def _cache_key(term: str, schedule_number: str) -> str:
        return f"{term}::{schedule_number}"

    def _load_cache(self) -> None:
        if not self.cache_path.is_file():
            return
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict) or payload.get("schema_version") != SEAT_CACHE_SCHEMA_VERSION:
            return
        records = payload.get("sections")
        if isinstance(records, dict):
            for raw in records.values():
                if not isinstance(raw, dict):
                    continue
                term = str(raw.get("term") or "").strip()
                schedule = str(raw.get("schedule_number") or "").strip()
                if term and schedule:
                    self._records[(term, schedule)] = dict(raw)
        sources = payload.get("sources")
        if isinstance(sources, dict):
            for url, raw in sources.items():
                if url not in self._sources or not isinstance(raw, dict):
                    continue
                value = _parse_iso_timestamp(raw.get("last_success_at"))
                if value is not None:
                    self._source_last_success[url] = value
                resolved_url = raw.get("resolved_url")
                if isinstance(resolved_url, str) and is_course_info_url(resolved_url):
                    self._resolved_url_by_source[url] = resolved_url
                source = self._sources[url]
                for field, destination in (
                    ("missing_class_numbers", self._missing_numbers_by_source),
                    ("unlisted_class_numbers", self._unlisted_numbers_by_source),
                ):
                    values = raw.get(field)
                    if not isinstance(values, list):
                        continue
                    cleaned = {x.strip() for x in values if isinstance(x, str) and x.strip()}
                    if field == "missing_class_numbers":
                        cleaned.intersection_update(source.schedule_to_term)
                    if cleaned:
                        destination[url] = cleaned
        # Seed only full disjoint-grid review candidates already retained in the
        # existing cache. No new cache fields; no claim of current removal.
        for url, missing in self._missing_numbers_by_source.items():
            observed = self._unlisted_numbers_by_source.get(url, set())
            expected = set(self._sources[url].schedule_to_term)
            if expected and missing == expected and observed and not observed & expected:
                self._inventory_retry_sources.add(url)
        # A cache write can now contain inventory-drift evidence without any
        # successful seat fetch. Never misreport that write as a live refresh.
        if self._source_last_success:
            self._last_success_at = max(self._source_last_success.values())

    def _build_retry_checkpoint_keys(self) -> dict[str, str]:
        """Bind deadlines to exact, single-offering inventory, not just a URL."""
        groups = {}
        for section in self.repository.sections:
            url = section.source_url
            if url not in self._sources:
                continue
            identity = tuple(str(value or "") for value in (
                section.term, section.term_code, section.subject, section.course_code,
                section.crse_id, section.crse_offer_nbr, section.acad_career,
                section.schedule_number, section.section_number,
            ))
            groups.setdefault(url, set()).add(identity)
        keys = {}
        for url, rows in groups.items():
            if not rows or any(not all(row[:8]) for row in rows):
                continue
            if len({row[:7] for row in rows}) != 1:
                continue
            payload = json.dumps([url, sorted(rows)], separators=(",", ":"), ensure_ascii=True)
            keys[url] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return keys

    @staticmethod
    def _valid_retry_checkpoint_deadline(failed, deadline, now) -> bool:
        # Exact existing deadline only; reject future/expired/corrupt entries.
        return (type(failed) in (int, float) and type(deadline) in (int, float)
                and 0 < failed <= now < deadline
                and deadline <= failed + SEAT_INVENTORY_MISMATCH_COOLDOWN_MAX_SECONDS)

    def _load_retry_checkpoint(self) -> None:
        path = self._retry_checkpoint_path
        try:
            if path.is_symlink() or not path.is_file():
                return
            with path.open("rb") as stream:
                raw = stream.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError("retry checkpoint exceeds size limit")
            payload = json.loads(raw)
            if (not isinstance(payload, dict) or payload.get("schema_version") != 1
                    or type(payload.get("schema_version")) is not int
                    or not isinstance(payload.get("deadlines"), dict)):
                raise ValueError("invalid retry checkpoint format")
            entries = payload["deadlines"]
            if len(entries) > 20000:
                raise ValueError("retry checkpoint exceeds entry limit")
        except (OSError, ValueError, RecursionError) as exc:
            LOGGER.warning("seat_retry_checkpoint_read_failed error_type=%s", type(exc).__name__)
            return
        self._retry_checkpoint_last_payload = payload
        now = time.time()
        for url, key in self._retry_checkpoint_keys.items():
            row = entries.get(key)
            if not isinstance(row, dict):
                continue
            failed, deadline = row.get("failed_at"), row.get("retry_after")
            if not self._valid_retry_checkpoint_deadline(failed, deadline, now):
                continue
            if self._source_last_success.get(url, 0.0) >= failed:
                continue
            self._source_retry_after[url] = max(self._source_retry_after.get(url, 0.0), deadline)
            self._retry_checkpoint_failed_at[url] = failed
            self._retry_checkpoint_restored += 1
        # Do NOT restore success timestamps, failure streaks, failure history,
        # inventory-review membership or missing/unlisted flags from this file.
        LOGGER.info("seat_retry_checkpoint_loaded restored=%s", self._retry_checkpoint_restored)

    def _retry_checkpoint_snapshot_locked(self) -> dict:
        now = time.time()
        rows = {}
        for url, failed in self._retry_checkpoint_failed_at.items():
            key = self._retry_checkpoint_keys.get(url)
            deadline = self._source_retry_after.get(url)
            if (key is not None and self._valid_retry_checkpoint_deadline(failed, deadline, now)
                    and self._source_last_success.get(url, 0.0) < failed):
                rows[key] = {"failed_at": failed, "retry_after": deadline}
        return {"schema_version": 1, "deadlines": rows}

    def _write_retry_checkpoint(self, payload) -> None:
        # Best-effort separate checkpoint; never make verified seat writes fail.
        path = self._retry_checkpoint_path
        temporary = None
        try:
            if path.is_symlink():
                raise OSError("retry checkpoint must not be a symlink")
            if not payload["deadlines"] and not path.exists():
                return
            if payload == self._retry_checkpoint_last_payload and path.is_file():
                return
            raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
            if len(raw) > 2 * 1024 * 1024 or len(payload["deadlines"]) > 20000:
                raise OSError("retry checkpoint exceeds limits")
            with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                                             prefix=".seat-retry-", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(path)
            self._retry_checkpoint_last_payload = payload
        except OSError as exc:
            LOGGER.warning("seat_retry_checkpoint_write_failed error_type=%s", type(exc).__name__)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    LOGGER.warning("seat_retry_checkpoint_cleanup_failed")

    def _apply_cached_records(self) -> None:
        updates: dict[tuple[str, str], dict[str, object]] = {}
        for key, raw in self._records.items():
            try:
                status = SeatStatus(str(raw.get("seat_status") or "unknown"))
            except ValueError:
                status = SeatStatus.UNKNOWN
            updates[key] = {
                "seat_status": status,
                "seats_available": raw.get("seats_available"),
                "seat_capacity": raw.get("seat_capacity"),
                "seats_enrolled": raw.get("seats_enrolled"),
                "seat_updated_at": raw.get("updated_at"),
                **{
                    name: raw[name]
                    for name in ("waitlist_available", "waitlist_capacity", "waitlist_total")
                    if name in raw and raw[name] is not None
                },
            }
        self.repository.apply_seat_updates(updates)

    def _flush_cache(self, *, force: bool = False) -> None:
        now = time.monotonic()
        with self._lock:
            if not self._dirty:
                return
            if not force and now - self._last_flush_monotonic < DEFAULT_CACHE_FLUSH_SECONDS:
                return
            retry_checkpoint = self._retry_checkpoint_snapshot_locked()
            records = {
                self._cache_key(term, schedule): dict(raw)
                for (term, schedule), raw in self._records.items()
            }
            sources = {
                url: {
                    "last_success_at": (
                        datetime.fromtimestamp(self._source_last_success[url], tz=timezone.utc).isoformat()
                        if url in self._source_last_success else None
                    ),
                    "resolved_url": self._resolved_url_by_source.get(url),
                    "missing_class_numbers": sorted(self._missing_numbers_by_source.get(url, ())),
                    "unlisted_class_numbers": sorted(self._unlisted_numbers_by_source.get(url, ())),
                }
                for url in (
                    self._source_last_success.keys()
                    | self._missing_numbers_by_source.keys()
                    | self._unlisted_numbers_by_source.keys()
                )
            }
            payload = {
                "schema_version": SEAT_CACHE_SCHEMA_VERSION,
                "updated_at": _utc_now(),
                "sections": records,
                "sources": sources,
            }
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
            temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            temporary.replace(self.cache_path)
            self._write_retry_checkpoint(retry_checkpoint)
        except OSError as exc:
            with self._lock:
                self._last_error = f"Seat cache write failed: {exc}"
            return
        with self._lock:
            self._dirty = False
            self._last_flush_monotonic = now

    def _rebuild_freshness_index_locked(self) -> None:
        """Index persisted timestamps once; caller holds the seat-service lock."""
        epochs = {
            key: _parse_iso_timestamp(raw.get("updated_at"))
            for key, raw in self._records.items()
        }
        self._freshness_epochs_by_key = epochs
        self._freshness_sorted_epochs = sorted(
            value for value in epochs.values() if value is not None
        )

    def _update_freshness_index_locked(
        self, cache_rows: Mapping[tuple[str, str], Mapping[str, object]],
    ) -> None:
        """Update only refreshed records, preserving accurate freshness transitions.

        An uninitialized (or externally modified) index is rebuilt lazily on
        the next status request. Neither this index nor its floats are persisted.
        """
        if not cache_rows:
            return
        epochs = self._freshness_epochs_by_key
        if epochs is not None:
            ordered = self._freshness_sorted_epochs
            for key, raw in cache_rows.items():
                previous = epochs.get(key)
                if previous is not None:
                    position = bisect_left(ordered, previous)
                    if position >= len(ordered) or ordered[position] != previous:
                        self._freshness_epochs_by_key = None
                        self._freshness_sorted_epochs = []
                        break
                    ordered.pop(position)
                current = _parse_iso_timestamp(raw.get("updated_at"))
                epochs[key] = current
                if current is not None:
                    insort(ordered, current)
            if len(epochs) != len(self._records):
                self._freshness_epochs_by_key = None
                self._freshness_sorted_epochs = []
        # Avoid reporting an old summary immediately after a verified update.
        self._freshness_counts = None
        self._term_snapshot = None

    def public_status(self) -> dict[str, object]:
        """Publish live status with short-lived cached *summary* counts.

        Actual section seats and last-refresh timestamps remain immediately live.
        Timestamp values are indexed once and updated incrementally.
        Summaries are cached for at most 10 seconds, or invalidated when
        verified rows change, with fresh + stale + pending = cached_sections.
        """
        now = time.time()
        monotonic_now = time.monotonic()
        with self._lock:
            cache_valid = (
                self._freshness_counts is not None
                and monotonic_now - self._freshness_built_at < DEFAULT_STATUS_COUNTS_CACHE_SECONDS
                and len(self._records) == self._freshness_record_total
            )
            if cache_valid:
                self._freshness_cache_hits += 1
            else:
                recount_start = time.perf_counter()
                if (
                    self._freshness_epochs_by_key is None
                    or len(self._freshness_epochs_by_key) != len(self._records)
                ):
                    self._rebuild_freshness_index_locked()
                verified = self._freshness_sorted_epochs
                # A timestamp exactly at the threshold is still fresh.
                stale_cached = bisect_left(verified, now - self.stale_after_seconds)
                fresh_cached = len(verified) - stale_cached
                pending_cached = len(self._records) - len(verified)
                self._freshness_counts = (fresh_cached, stale_cached, pending_cached)
                self._freshness_record_total = len(self._records)
                self._freshness_built_at = monotonic_now
                self._freshness_cache_misses += 1
                self._freshness_last_recount_ms = (time.perf_counter() - recount_start) * 1000.0
                if self._freshness_last_recount_ms >= 250.0:
                    LOGGER.warning(
                        "slow_seat_status_recount duration_ms=%.1f records=%d",
                        self._freshness_last_recount_ms, len(self._records),
                    )

            fresh_cached, stale_cached, pending_cached = self._freshness_counts
            age = None if self._last_success_at is None else max(0.0, now - self._last_success_at)
            return {
                "enabled": self.enabled,
                "running": bool(self._thread and self._thread.is_alive()),
                "refreshable_course_pages": len(self._sources),
                "cached_sections": len(self._records),
                "fresh_cached_sections": fresh_cached,
                "stale_cached_sections": stale_cached,
                "pending_cached_sections": pending_cached,
                "last_success_at": (
                    datetime.fromtimestamp(self._last_success_at, tz=timezone.utc).isoformat()
                    if self._last_success_at is not None
                    else None
                ),
                "age_seconds": round(age, 1) if age is not None else None,
                "browser_poll_seconds": self.browser_poll_seconds,
                "stale_after_seconds": self.stale_after_seconds,
                "priority_interval_seconds": self.priority_interval_seconds,
                "preferred_term": self.preferred_term,
                "subject_session_reuse_enabled": self.subject_session_reuse_enabled,
                "preferred_source_pages": len(self._preferred_sources),
                "saved_priority_sources": len(self._saved_interests),
                "other_source_pages": len(self._other_sources),
                "seat_refresh_throughput": self._seat_refresh_throughput_locked(),
            }

    def public_term_freshness(self) -> dict[str, object]:
        """Public, read-only per-term *verified* coverage (no class identifiers).

        The costlier per-term recount is intentionally outside public_status():
        health/search/seat-status polling stays inexpensive. Existing cached
        snapshots and per-source validation remain authoritative.
        """
        rows = self._semester_freshness()
        return {
            "preferred_term": self.preferred_term,
            "stale_after_seconds": self.stale_after_seconds,
            "terms": [{
                key: row[key]
                for key in (
                    "term", "refreshable_sections", "source_pages",
                    "cached_sections", "fresh_cached_sections",
                    "stale_cached_sections", "pending_cached_sections",
                    "uncached_sections", "fresh_percent",
                )
            } for row in rows],
        }

    def missing_section_keys(self) -> set[str]:
        """Physical keys absent from the last trustworthy complete course grid."""
        with self._lock:
            keys: set[str] = set()
            for url, numbers in self._missing_numbers_by_source.items():
                source = self._sources.get(url)
                if source is None:
                    continue
                for number in numbers:
                    term = source.schedule_to_term.get(number)
                    if term is not None:
                        keys.add(f"{term}::{number}")
            return keys

    def unlisted_source_urls(self) -> set[str]:
        """Sources with newly observed numbers needing a targeted detail rescrape."""
        with self._lock:
            return {url for url, values in self._unlisted_numbers_by_source.items()
                    if values and url in self._sources}

    def inventory_drift_status(self) -> dict[str, object]:
        """Admin-only read-only inventory-change telemetry."""
        with self._lock:
            missing = sorted(self.missing_section_keys())
            unlisted = sorted({
                f"{','.join(self._sources[url].course_codes)}::{number}"
                for url, numbers in self._unlisted_numbers_by_source.items()
                if url in self._sources
                for number in numbers
            })
            return {
                "missing_section_candidates": len(missing),
                "missing_section_examples": missing[:20],
                "unlisted_class_numbers": len(unlisted),
                "unlisted_class_examples": unlisted[:20],
            }

    def missing_number_source_urls(self) -> set[str]:
        """Minimal, lock-safe failure query for removal review.

        Avoid rebuilding the full admin health response and scanning TBA targets
        every time the Possible Removed Classes dashboard refreshes.
        """
        with self._lock:
            return {
                source_url
                for source_url, failure in self._failure_history.items()
                if "contains none of the expected class numbers" in str(failure.get("detail", ""))
                and not bool(failure.get("resolved", False))
                and not (
                    (success := self._source_last_success.get(source_url)) is not None
                    and success > float(failure.get("last_failed_timestamp") or 0.0)
                )
            }

    def _record_duration_locked(self, duration: float) -> None:
        """Called under self._lock; retain only the last 100 attempt durations."""
        self._recent_durations.append(duration)
        if duration >= SLOW_SEAT_REFRESH_SECONDS:
            self._slow_refresh_attempts += 1

    def _semester_freshness(self) -> list[dict[str, object]]:
        """Admin-only stats for unique refreshable physical classes by term."""
        now = time.time()
        monotonic_now = time.monotonic()
        with self._lock:
            cached = (
                self._term_snapshot is not None
                and monotonic_now - self._term_snapshot_built_at < DEFAULT_STATUS_COUNTS_CACHE_SECONDS
                and self._term_snapshot_records == len(self._records)
            )
            if cached:
                return self._term_snapshot
            rows: list[dict[str, object]] = []
            for term, keys in sorted(self._term_physical_keys.items()):
                fresh = stale = pending = cached_count = 0
                for key in keys:
                    record = self._records.get(key)
                    if record is None:
                        continue
                    cached_count += 1
                    timestamp = _parse_iso_timestamp(record.get('updated_at'))
                    if timestamp is None:
                        pending += 1
                    elif max(0.0, now - timestamp) > self.stale_after_seconds:
                        stale += 1
                    else:
                        fresh += 1
                total = len(keys)
                rows.append({
                    'term': term,
                    'refreshable_sections': total,
                    'source_pages': len(self._term_source_pages.get(term, ())),
                    'cached_sections': cached_count,
                    'fresh_cached_sections': fresh,
                    'stale_cached_sections': stale,
                    'pending_cached_sections': pending,
                    'uncached_sections': total - cached_count,
                    'fresh_percent': round(100.0 * fresh / total, 1) if total else 0.0,
                })
            self._term_snapshot = rows
            self._term_snapshot_built_at = monotonic_now
            self._term_snapshot_records = len(self._records)
            return rows

    def _seat_refresh_throughput_locked(self) -> dict[str, object]:
        """Rolling successful/failed page and section rates (service lifetime only).

        Call with ``self._lock`` held. Never scan repository sections here.
        All events are in-memory and the ring buffer is bounded.
        """
        now = time.time()
        minute = now - 60.0
        five_minutes = now - 300.0
        while self._seat_throughput_events and self._seat_throughput_events[0][0] < five_minutes:
            self._seat_throughput_events.popleft()
        recent = [entry for entry in self._seat_throughput_events if entry[0] >= minute]
        while self._seat_stage_durations and self._seat_stage_durations[0][0] < five_minutes:
            self._seat_stage_durations.popleft()
        context_seconds = [
            seconds for _, stage, seconds in self._seat_stage_durations if stage == "context"
        ]
        page_seconds = [
            seconds for _, stage, seconds in self._seat_stage_durations if stage == "page"
        ]
        viewed_seconds = [
            seconds for _, stage, seconds in self._seat_stage_durations if stage == "viewed_worker"
        ]
        # Bounded in-memory stage samples; no URLs or student identifiers.
        phase_names = (
            "direct", "session_reset", "bootstrap", "retry",
            "subject_recovery", "detail_recovery", "empty_subject",
            "empty_detail", "empty_narrow_subject", "empty_narrow_detail", "linked_modals", "viewed_modal",
        )
        phase_summary = {}
        for phase in phase_names:
            durations = [
                seconds for _, stage, seconds in self._seat_stage_durations
                if stage == phase
            ]
            phase_summary[phase] = {
                "attempts": len(durations),
                "seconds": round(sum(durations), 3),
                "max_seconds": round(max(durations), 3) if durations else None,
            }
        return {
            "seat_refresh_phases_last_300s": phase_summary,
            "subject_context_diagnostics_last_300s": self._subject_context_diagnostics_locked(),
            "adaptive_subject_reuse": self._adaptive_reuse_status_locked(),
            "seat_failure_cost_last_300s": self._failure_cost_summary_locked(),
            "empty_grid_recovery_precheck": self._empty_grid_precheck_status_locked(),
            "narrow_empty_grid_recovery": self._narrow_empty_status_locked(),
            "context_batch_selection": self._context_batch_selection_status_locked(),
            "routine_root_redirection": {
                "schema_version": 1,
                "redirects_last_300s": sum(kind == "routine_root_redirected"
                                          for _, kind, _ in self._seat_throughput_events),
                "originals_awaiting_attempt": len(self._routine_root_bypassed),
            },
            "recent_subject_parse_cache": {
                "schema_version": 1,
                "parse_attempts_last_300s": sum(kind == "subject_snapshot_parse_attempt"
                                                for _, kind, _ in self._seat_throughput_events),
                "cache_hits_last_300s": sum(kind == "subject_snapshot_parse_hit"
                                             for _, kind, _ in self._seat_throughput_events),
                "parse_seconds_last_300s": round(sum(seconds for _, stage, seconds in self._seat_stage_durations
                                                        if stage == "subject_snapshot_parse"), 3),
            },
            "inventory_retry_lane": self._inventory_retry_lane_status_locked(),
            "section_aware_tail": {
                "schema_version": 1,
                "interval": SEAT_TAIL_INTERVAL,
                "age_seconds": SEAT_TAIL_AGE_SECONDS,
                "revisit_seconds": SEAT_TAIL_REVISIT_SECONDS,
                "selected_last_300s": sum(kind == "tail_root_selected"
                                         for _, kind, _ in self._seat_throughput_events),
                "completed_last_300s": sum(kind == "tail_root_completed"
                                          for _, kind, _ in self._seat_throughput_events),
                "productive_last_300s": sum(kind == "tail_root_completed" and count > 0
                                           for _, kind, count in self._seat_throughput_events),
                "recovered_sections_last_300s": sum(count for _, kind, count in self._seat_throughput_events
                                                   if kind == "tail_root_completed"),
            },
            "subject_session_reuse": {
                "guard_version": 2,
                "same_term_only": True,
                "max_consecutive": SEAT_REUSE_MAX_CONSECUTIVE,
                "cooldown_seconds": SEAT_REUSE_COOLDOWN_SECONDS,
                "consecutive_verified": self._subject_reuse_guard.streak,
                "cooldown_remaining_seconds": round(max(0.0, self._subject_reuse_guard.blocked_until - time.monotonic()), 1),
                "last_cooldown_reason": self._subject_reuse_guard.last_reason,
                "cooldowns_last_300s": sum(kind == "reuse_cooldown" for _, kind, _ in self._seat_throughput_events),
                "blocked_last_300s": {
                    reason: sum(kind == "reuse_blocked_" + reason for _, kind, _ in self._seat_throughput_events)
                    for reason in ("cooldown", "term", "source", "generation", "limit")
                },
                "enabled": self.subject_session_reuse_enabled,
                "attempts_last_300s": sum(kind == "reuse_attempt" for _, kind, _ in self._seat_throughput_events),
                "verified_last_300s": sum(kind == "reuse_verified" for _, kind, _ in self._seat_throughput_events),
                "fallbacks_last_300s": sum(kind == "reuse_fallback" for _, kind, _ in self._seat_throughput_events),
                "internal_resets_last_300s": sum(kind == "reuse_internal_reset" for _, kind, _ in self._seat_throughput_events),
            },
            "recovery_deferred_last_300s": sum(
                kind == "recovery_deferred" for _, kind, _ in self._seat_throughput_events
            ),
            "linked_modal_deferred_last_300s": sum(
                kind == "linked_modal_deferred" for _, kind, _ in self._seat_throughput_events
            ),
            "viewed_grid_harvest": {
                "schema_version": 1,
                "harvests_last_300s": sum(kind == "viewed_grid_harvest" for _, kind, _ in self._seat_throughput_events),
                "additional_sections_last_300s": sum(count for _, kind, count in self._seat_throughput_events if kind == "viewed_grid_harvest"),
            },
            "viewed_class_verified_last_300s": sum(
                kind == "viewed_verified" for _, kind, _ in self._seat_throughput_events
            ),
            "viewed_class_unverified_last_300s": sum(
                kind == "viewed_unverified" for _, kind, _ in self._seat_throughput_events
            ),
            "worker_stage_timing_last_300s": {
                "window_seconds": 300,
                "context_attempts": len(context_seconds),
                "context_seconds": round(sum(context_seconds), 3),
                "context_avg_seconds": (
                    round(sum(context_seconds) / len(context_seconds), 3)
                    if context_seconds else None
                ),
                "context_max_seconds": (round(max(context_seconds), 3) if context_seconds else None),
                "course_page_attempts": len(page_seconds),
                "viewed_class_attempts": len(viewed_seconds),
                "viewed_class_seconds": round(sum(viewed_seconds), 3),
                "course_page_seconds": round(sum(page_seconds), 3),
                "course_page_avg_seconds": (
                    round(sum(page_seconds) / len(page_seconds), 3)
                    if page_seconds else None
                ),
                "course_page_max_seconds": (round(max(page_seconds), 3) if page_seconds else None),
            },
            "window_seconds": 60,
            "successful_course_pages_last_60s": sum(kind == "success" for _, kind, _ in recent),
            "verified_viewed_classes_last_60s": sum(
                kind == "viewed_verified" for _, kind, _ in recent
            ),
            "failed_course_pages_last_60s": sum(kind == "failure" for _, kind, _ in recent),
            "section_updates_last_60s": sum(
                count for _, kind, count in recent
                if kind in {"success", "viewed_verified"}
            ),
            "subject_context_rehydrates_last_60s": sum(kind == "context" for _, kind, _ in recent),
            "affinity_reorders_last_60s": sum(kind == "batch" for _, kind, _ in recent),
            "priority_preemptions_last_60s": sum(kind == "priority" for _, kind, _ in recent),
            "saved_priority_selections_last_60s": sum(kind == "saved" for _, kind, _ in recent),
            "routine_selections_last_60s": sum(kind == "routine" for _, kind, _ in recent),
            "context_followup_selections_last_60s": sum(
                kind == "context_followup" for _, kind, _ in recent
            ),
            "routine_context_followups_last_60s": sum(
                kind == "routine_context_followup" for _, kind, _ in recent
            ),
            "viewed_chain_followups_last_60s": sum(
                kind == "viewed_chain_followup" for _, kind, _ in recent
            ),
            "successful_course_pages_last_300s": sum(
                kind == "success" for _, kind, _ in self._seat_throughput_events
            ),
            "failed_course_pages_last_300s": sum(
                kind == "failure" for _, kind, _ in self._seat_throughput_events
            ),
            "subject_context_rehydrates_last_300s": sum(
                kind == "context" for _, kind, _ in self._seat_throughput_events
            ),
            "affinity_reorders_last_300s": sum(
                kind == "batch" for _, kind, _ in self._seat_throughput_events
            ),
            "priority_preemptions_last_300s": sum(
                kind == "priority" for _, kind, _ in self._seat_throughput_events
            ),
            "saved_priority_selections_last_300s": sum(
                kind == "saved" for _, kind, _ in self._seat_throughput_events
            ),
            "routine_selections_last_300s": sum(
                kind == "routine" for _, kind, _ in self._seat_throughput_events
            ),
            "context_followup_selections_last_300s": sum(
                kind == "context_followup" for _, kind, _ in self._seat_throughput_events
            ),
            "routine_context_followups_last_300s": sum(
                kind == "routine_context_followup" for _, kind, _ in self._seat_throughput_events
            ),
            "viewed_chain_followups_last_300s": sum(
                kind == "viewed_chain_followup" for _, kind, _ in self._seat_throughput_events
            ),
        }

    def admin_status(self) -> dict[str, object]:
        public = self.public_status()
        all_tba, refreshable_tba, tba_sources = self._tba_instructor_targets()
        freshness = self._semester_freshness()
        with self._lock:
            throughput = self._seat_refresh_throughput_locked()
            failures: list[dict[str, object]] = []
            for source_url, retained in reversed(self._failure_history.items()):
                failed_at = float(retained.get("last_failed_timestamp") or 0.0)
                last_success_at = self._source_last_success.get(source_url)
                failures.append(
                    {
                        key: value
                        for key, value in retained.items()
                        if key != "last_failed_timestamp"
                    }
                    | {
                        "resolved": bool(
                            retained.get("resolved", last_success_at and last_success_at > failed_at)
                        )
                    }
                )
            public.update(
                {
                    "last_attempt_at": (
                        datetime.fromtimestamp(self._last_attempt_at, tz=timezone.utc).isoformat()
                        if self._last_attempt_at is not None
                        else None
                    ),
                    "last_full_cycle_at": (
                        datetime.fromtimestamp(self._last_full_cycle_at, tz=timezone.utc).isoformat()
                        if self._last_full_cycle_at is not None
                        else None
                    ),
                    "last_course": self._last_course,
                    "last_error": self._last_error,
                    "last_refresh_duration_seconds": self._last_refresh_duration_seconds,
                    "last_sections_updated": self._last_sections_updated,
                    "last_instructor_updates": self._last_instructor_updates,
                    "tba_instructor_physical_sections": len(refreshable_tba),
                    "all_tba_instructor_physical_sections": len(all_tba),
                    "tba_instructor_course_pages": len(tba_sources),
                    "instructor_cache_records": len(self._instructor_records),
                    "successful_course_refreshes": self._successful_sources,
                    "seat_refresh_throughput": throughput,
                    "failed_course_refreshes": self._failed_sources,
                    "requests_completed": self._requests_completed,
                    "priority_sources": len(self._interests),
                    "saved_priority_sources": len(self._saved_interests),
                    "manual_refresh_pending": len(self._manual_queue),
                    "refreshable_course_codes": sorted(self._source_by_course_code),
                    "seat_failures": failures,
                    "seat_failure_retention_limit": MAX_RETAINED_SEAT_FAILURES,
                    "inventory_drift": self.inventory_drift_status(),
                    "inventory_mismatch_sources_since_start": sum(
                        1 for failure in self._failure_history.values()
                        if failure.get("error_type") == "SeatInventoryMismatchError"
                        and not failure.get("resolved", False)
                    ),
                    "inventory_empty_course_sources_since_start": sum(
                        1 for failure in self._failure_history.values()
                        if failure.get("inventory_reason") == "no_scheduled_classes"
                        and not failure.get("resolved", False)
                    ),
                    "unverified_empty_course_sources_since_start": sum(
                        1 for failure in self._failure_history.values()
                        if failure.get("error_type") == "SeatUnverifiedEmptyGridError"
                        and not failure.get("resolved", False)
                    ),
                    "empty_grid_recovery_successes_since_start": self._empty_grid_recovery_successes,
                    "request_delay_seconds": self.request_delay_seconds,
                    "semester_freshness": [
                        dict(row,
                             attempts_since_start=self._term_attempts.get(str(row["term"]), 0),
                             successes_since_start=self._term_successes.get(str(row["term"]), 0),
                             failures_since_start=self._term_failures.get(str(row["term"]), 0),
                             source_pages_successful_since_start=len(
                                 self._successful_since_start.intersection(
                                     self._term_source_pages.get(str(row["term"]), ())
                                 )
                             )) for row in freshness
                    ],
                    "cooldown_sources": sum(
                        until > time.time() for until in self._source_retry_after.values()
                    ),
                    "slow_refresh_attempts": self._slow_refresh_attempts,
                    "recent_duration_samples": len(self._recent_durations),
                    "recent_duration_avg_seconds": (
                        round(sum(self._recent_durations) / len(self._recent_durations), 3)
                        if self._recent_durations else None
                    ),
                    "recent_duration_p95_seconds": (
                        round(sorted(self._recent_durations)[
                            (95 * len(self._recent_durations) + 99) // 100 - 1
                        ], 3) if self._recent_durations else None
                    ),
                    "seat_status_cache_hits": self._freshness_cache_hits,
                    "seat_status_cache_misses": self._freshness_cache_misses,
                    "seat_status_last_recount_ms": round(self._freshness_last_recount_ms, 3),
                    "seat_update_performance": self.repository.seat_update_performance(),
                    "priority_interval_seconds": self.priority_interval_seconds,
                    "stale_after_seconds": self.stale_after_seconds,
                }
            )
        return public

    def seat_records(
        self, schedule_numbers: Sequence[str], *, section_keys: Sequence[str] = (),
    ) -> dict[str, dict[str, object]]:
        unqualified = {str(value).strip() for value in schedule_numbers if str(value).strip()}
        qualified = set()
        for raw in section_keys:
            term, separator, schedule = str(raw).strip().rpartition("::")
            if separator and term and schedule:
                qualified.add((term, schedule))
        wanted = unqualified | {schedule for _term, schedule in qualified}
        current = self.repository.seat_snapshot(tuple(wanted))
        records: dict[str, dict[str, object]] = {}
        for (term, schedule), section in current.items():
            if schedule not in unqualified and (section.term, schedule) not in qualified:
                continue
            cached = self._records.get((term, schedule), {})
            records[f"{section.term}::{schedule}"] = {
                "schedule_number": schedule,
                "term": section.term,
                "seat_status": section.seat_status.value,
                "seats_available": section.seats_available,
                "seat_capacity": section.seat_capacity,
                "seats_enrolled": section.seats_enrolled,
                "waitlist_available": section.waitlist_available,
                "waitlist_capacity": section.waitlist_capacity,
                "waitlist_total": section.waitlist_total,
                "instructor": section.instructor,
                "updated_at": section.seat_updated_at or cached.get("updated_at"),
            }
        return records
