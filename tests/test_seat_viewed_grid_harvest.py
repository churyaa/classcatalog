"""Repository integration tests for optional sibling harvesting, no SDSU calls."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS
import time
import pytest
from classcatalog.models import SeatStatus
from classcatalog.repository import CourseRepository
from classcatalog.seats import SeatRefreshService, _utc_now
from classcatalog.scraping.session import RawClassDetailPage, RawClassDetailTabPage, _LoadedCourseInfoPage
from test_seat_empty_recovery import _service, NUMBERS, _parsed

URL='https://cmsweb.cms.sdsu.edu/psc/CSDPRD/EMPLOYEE/SA/c/SSR_STUDENT_FL.SSR_CRSE_INFO_FL.GBL?Page=SSR_CRSE_INFO_FL&STRM=2273&CRSE_ID=037075&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD'

def fixture(tmp_path, monkeypatch):
    monkeypatch.setenv('CLASSCATALOG_SEAT_REUSE_SUBJECT_SESSION','1')
    original=_service(tmp_path)
    sections=tuple(x.model_copy(update={'source_url':URL}) for x in original.repository.sections)
    s=SeatRefreshService(CourseRepository(sections), cache_path=tmp_path/'harvest.json', instructor_cache_path=tmp_path/'inst.json',preferred_term='Spring 2027',request_delay_seconds=0)
    s._interests[URL]=time.time()+300
    s._viewed_class_expirations[(URL,NUMBERS[0])]=time.time()+300
    parsed=_parsed(numbers=NUMBERS)
    monkeypatch.setattr('classcatalog.seats.parse_course_info_page',lambda *_a,**_kw:parsed)
    monkeypatch.setattr('classcatalog.seats.find_class_number_actions',lambda *_:())
    live=NS(class_number=NUMBERS[0],selected_tab_value='CA',seats_available=4,seat_capacity=20,seats_enrolled=16,status=SeatStatus.OPEN,course_label='HIST 110')
    monkeypatch.setattr('classcatalog.seats.parse_class_information_page',lambda *_:live)
    class Client:
        public_session_generation=1
        calls=0
        snapshot=_LoadedCourseInfoPage(canonical_url=URL,state_url=URL,html='grid',expansion_count=0)
        change_generation=False
        def fetch_class_detail_tab_page(self,*args):
            self.calls+=1
            if self.change_generation:self.public_session_generation+=1
            return NS(html='CA',course_grid_snapshot=self.snapshot)
    return s, Client(), parsed, live

def test_verified_modal_harvests_siblings_without_extra_requests(tmp_path,monkeypatch):
    s,c,p,l=fixture(tmp_path,monkeypatch)
    assert s._refresh_viewed_class_fast(c,URL)=='verified'
    assert c.calls==1
    assert len(s._records)==len(NUMBERS)
    assert s._records[('2273',NUMBERS[0])]['seats_available']==4
    assert all(s._records[('2273',n)]['seats_available']==5 for n in NUMBERS[1:])
    assert URL not in s._source_last_success
    assert s._successful_sources==0
    assert not s._missing_numbers_by_source and not s._unlisted_numbers_by_source
    m=s.public_status()['seat_refresh_throughput']
    assert m['viewed_class_verified_last_300s']==1
    assert m['viewed_grid_harvest']['additional_sections_last_300s']==len(NUMBERS)-1
    assert m['successful_course_pages_last_300s']==0

@pytest.mark.parametrize('guard',['wrong_term','incomplete','wrong_url','duplicate','missing','review','generation','no_snapshot'])
def test_rejected_grid_preserves_verified_modal(tmp_path,monkeypatch,guard):
    s,c,p,l=fixture(tmp_path,monkeypatch)
    if guard=='wrong_term': p.term='Fall 2026'
    elif guard=='incomplete':p.options_complete=False
    elif guard=='wrong_url':c.snapshot=_LoadedCourseInfoPage(canonical_url=URL.replace('2273','2275'),state_url=URL,html='grid',expansion_count=0)
    elif guard=='duplicate':p.options=(*p.options,p.options[-1])
    elif guard=='missing':p.options=p.options[:-1]
    elif guard=='review':s._inventory_retry_sources.add(URL)
    elif guard=='generation':c.change_generation=True
    elif guard=='no_snapshot':c.snapshot=None
    assert s._refresh_viewed_class_fast(c,URL)=='verified'
    assert c.calls==1
    assert set(s._records)=={('2273',NUMBERS[0])}
    assert s.public_status()['seat_refresh_throughput']['viewed_grid_harvest']['additional_sections_last_300s']==0

def test_modal_failure_never_harvests(tmp_path,monkeypatch):
    s,c,p,l=fixture(tmp_path,monkeypatch);l.class_number='wrong'
    assert s._refresh_viewed_class_fast(c,URL)=='unverified'
    assert c.calls==1 and not s._records

def test_fresh_and_waitlisted_siblings_unchanged(tmp_path,monkeypatch):
    s,c,p,l=fixture(tmp_path,monkeypatch)
    key=('2273',NUMBERS[1]);s._records[key]={'updated_at':_utc_now(),'seats_available':19}
    p.options[2].status=SeatStatus.WAITLIST
    assert s._refresh_viewed_class_fast(c,URL)=='verified'
    assert s._records[key]['seats_available']==19
    assert ('2273',NUMBERS[2]) not in s._records

def test_snapshot_fields_backward_compatible():
    m=RawClassDetailPage('1','action',URL,URL,URL,'modal')
    t=RawClassDetailTabPage('1','CA','Class Availability','action',URL,URL,'tab')
    assert m.course_grid_snapshot is None and t.course_grid_snapshot is None
    grid=_LoadedCourseInfoPage(canonical_url=URL,state_url=URL,html='secret response',expansion_count=0)
    t2=RawClassDetailTabPage('1','CA','Class Availability','action',URL,URL,'tab',course_grid_snapshot=grid)
    assert t==t2 and 'secret response' not in repr(t2)
