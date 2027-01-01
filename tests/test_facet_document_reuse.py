"""Regression tests for sharing a read-only response tree within facet checks."""
import pytest
from classcatalog.scraping import facet_parser as facets
from classcatalog.scraping.session import SdsuPeopleSoftSession, PeopleSoftSessionError

CASES = [
    ('<html><body>no filters</body></html>', False),
    ('<fieldset><legend>Class Status</legend><input name="PTS_SELECT$2" id="PTS_SELECT$2" checked><label for="PTS_SELECT$2">Open Classes</label></fieldset>', True),
    ('<fieldset><legend>Class Status</legend><input name="PTS_SELECT$2" id="PTS_SELECT$2" aria-checked="true"><label for="PTS_SELECT$2">Open Classes Only</label></fieldset>', True),
    ('<fieldset><legend>Class Status</legend><input name="PTS_SELECT$2" id="PTS_SELECT$2"><label for="PTS_SELECT$2">Open Classes</label></fieldset>', False),
    ('<div title="Selected Filters"><a>Open Classes</a></div>', True),
    ('<div id="breadcrumb_1"><span> Open Classes Only </span></div>', True),
    ('<table title="Selected Filters"><tr><td><button aria-label="Remove Open Classes Only filter"></button></td></tr></table>', True),
    ('<div id="breadcrumb_1"><a title="Remove Open Classes filter"></a></div>', True),
    ('<div title="Selected Filters"><a>Closed Classes</a></div>', False),
    ('<div><a>Open Classes</a><button aria-label="Remove Open Classes filter"></button></div>', False),
    ('<fieldset><legend>Other</legend><input name="PTS_SELECT$2" id="PTS_SELECT$2" checked><label for="PTS_SELECT$2">Open Classes</label></fieldset>', False),
    ('<div id="breadcrumb_1"><button aria-label="Remove Open Classes Only filters"></button></div>', False),
]

@pytest.mark.parametrize('html, expected', CASES)
def test_open_status_matches_individual_checks(html, expected):
    labels = ('Open Classes', 'Open Classes Only')
    assert facets.is_any_facet_choice_selected(html, group='Class Status', labels=labels) is expected
    assert any(facets.is_facet_choice_selected(html, group='Class Status', label=x) for x in labels) is expected
    assert SdsuPeopleSoftSession._open_only_selected(html) is expected


def test_one_constructor_and_no_cross_response_cache(monkeypatch):
    original = facets.BeautifulSoup
    calls = []
    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(facets, 'BeautifulSoup', counted)
    assert not SdsuPeopleSoftSession._open_only_selected(CASES[0][0])
    assert len(calls) == 1
    assert SdsuPeopleSoftSession._open_only_selected(CASES[4][0])
    assert len(calls) == 2
    assert not SdsuPeopleSoftSession._open_only_selected(CASES[0][0])
    assert len(calls) == 3


def test_assert_still_rejects_selected_breadcrumb():
    with pytest.raises(PeopleSoftSessionError, match='still reports'):
        SdsuPeopleSoftSession._assert_open_only_disabled(CASES[4][0], context='fixture')


def test_assert_still_rejects_legacy_checked_control():
    html = '<form><input name="PTS_SELECT$0" id="PTS_SELECT$0" checked><label for="PTS_SELECT$0">Open Classes Only</label></form>'
    with pytest.raises(PeopleSoftSessionError, match='still reports'):
        SdsuPeopleSoftSession._assert_open_only_disabled(html, context='fixture')


def test_assert_accepts_absent_control():
    SdsuPeopleSoftSession._assert_open_only_disabled(CASES[0][0], context='fixture')
