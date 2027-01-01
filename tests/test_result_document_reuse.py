"""Regression tests for operation-local result document inspection."""
from pathlib import Path

import pytest
from classcatalog.scraping import parser
from classcatalog.scraping.session import RawSubjectPages, SdsuPeopleSoftSession

FIXTURES = Path(__file__).parent / 'fixtures' / 'sdsu'
BASE_URL = 'https://cmsweb.cms.sdsu.edu/psc/CSDPRD/EMPLOYEE/SA/c/SSR_STUDENT_FL.SSR_CLSRCH_ES_FL.GBL?SEARCH_TEXT=CS&ES_STRM=2267'
ARGS = dict(term='Fall 2026', term_code='2267', base_url=BASE_URL)

@pytest.mark.parametrize('name', ['initial_cs.html', 'all_statuses_cs.html', 'filtered_cs.html', 'filtered_all_statuses_cs.html', 'partial_response.xml', 'no_results.html', 'no_results_live.html'])
def test_inspection_matches_existing_parser(name):
    html = (FIXTURES/name).read_text(encoding='utf-8')
    inspected = parser.inspect_result_page(html)
    assert inspected.row_count == parser.count_result_rows(html)
    assert inspected.capped == parser.has_result_cap_warning(html)
    assert inspected.parse_courses(**ARGS) == parser.parse_result_rows(html, **ARGS)
    assert inspected.parse_courses(**ARGS) == inspected.parse_courses(**ARGS)


def test_strict_subject_still_rejects_fuzzy_rows():
    html = (FIXTURES/'initial_cs.html').read_text(encoding='utf-8')
    with pytest.raises(parser.ResultParseError, match="contained 'CSP 600'"):
        parser.inspect_result_page(html).parse_courses(**ARGS, expected_subject='CS', strict_subject=True)


def test_different_normalized_input_keeps_raw_cap(monkeypatch):
    raw = '<p>Search results have exceeded a limit</p>'
    normalized = (FIXTURES/'filtered_cs.html').read_text(encoding='utf-8')
    monkeypatch.setattr(parser, 'normalize_people_soft_response', lambda _html: normalized)
    inspected = parser.inspect_result_page(raw)
    assert inspected.capped is True
    assert inspected.row_count == 3
    assert len(inspected.parse_courses(**ARGS)) == 2


def test_identical_page_reused_only_within_operation(monkeypatch):
    html = (FIXTURES/'filtered_all_statuses_cs.html').read_text(encoding='utf-8')
    original = parser.BeautifulSoup
    calls = []
    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(parser, 'BeautifulSoup', count)
    pages = RawSubjectPages(subject='CS', term='Fall 2026', term_code='2267', search_url=BASE_URL,
                            initial_html=html, filtered_html=html, exact_facet_applied=True)
    client = SdsuPeopleSoftSession.__new__(SdsuPeopleSoftSession)
    for expected in (1, 2):
        result = client.parse_subject_pages(pages)
        assert len(calls) == expected
        assert result.complete and result.initial_result_count == result.filtered_result_count == 4
        assert len(result.courses) == 3


def test_distinct_pages_two_constructions(monkeypatch):
    initial = (FIXTURES/'initial_cs.html').read_text(encoding='utf-8')
    filtered = (FIXTURES/'filtered_all_statuses_cs.html').read_text(encoding='utf-8')
    original = parser.BeautifulSoup
    calls = []
    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(parser, 'BeautifulSoup', count)
    pages = RawSubjectPages(subject='CS', term='Fall 2026', term_code='2267', search_url=BASE_URL,
                            initial_html=initial, filtered_html=filtered, exact_facet_applied=True)
    result = SdsuPeopleSoftSession.__new__(SdsuPeopleSoftSession).parse_subject_pages(pages)
    assert len(calls) == 2
    assert result.initial_result_count == 2 and result.filtered_result_count == 4
    assert result.initial_result_cap_warning and not result.filtered_result_cap_warning and result.complete
    assert [hit.course_code for hit in result.courses] == ['CS 150', 'CS 155', 'CS 160']
