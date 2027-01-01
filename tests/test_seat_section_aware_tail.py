"""Repository integration tests for bounded severe-section recovery. No SDSU calls."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS
import time
import pytest
from classcatalog.models import SeatStatus
from classcatalog.repository import CourseRepository
from classcatalog.seats import SeatRefreshService, MAX_LINKED_SEAT_MODAL_LOOKUPS_PER_SOURCE
from test_seat_empty_recovery import _service, NUMBERS, _parsed

BASE='https://cmsweb.cms.sdsu.edu/psc/CSDPRD/EMPLOYEE/SA/c/SSR_STUDENT_FL.SSR_CRSE_INFO_FL.GBL?Page=SSR_CRSE_INFO_FL&STRM=2273&CRSE_ID='
TAIL=BASE+'037075&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD'
NORMAL=BASE+'037076&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD'
OTHER=BASE.replace('2273','2275')+'037077&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD'
POOL=('_preferred_cursor',None)

def iso(epoch):
    return datetime.fromtimestamp(epoch,tz=timezone.utc).isoformat()

@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setenv('CLASSCATALOG_SEAT_REUSE_SUBJECT_SESSION','1')
    original=_service(tmp_path)
    rows=[x.model_copy(update={'source_url':TAIL}) for x in original.repository.sections]
    base=rows[0]
    rows.append(base.model_copy(update={'id':'normal-root','source_url':NORMAL,'course_code':'HIST 111','catalog_number':'111','schedule_number':'88888','crse_id':'037076'}))
    rows.append(base.model_copy(update={'id':'summer-root','source_url':OTHER,'course_code':'HIST 112','catalog_number':'112','schedule_number':'77777','term':'Summer 2027','term_code':'2275','crse_id':'037077'}))
    s=SeatRefreshService(CourseRepository(tuple(rows)),cache_path=tmp_path/'tail.json',instructor_cache_path=tmp_path/'tail-instructors.json',preferred_term='Spring 2027',request_delay_seconds=0)
    now=time.time()
    s._source_last_success.update({NORMAL:now-2*86400,TAIL:now-7200,OTHER:now-86400})
    for key,age in [(('2273','88888'),2*86400),(('2275','77777'),86400),*((('2273',number),4*86400) for number in NUMBERS)]:
        s._records[key]={'term':key[0],'schedule_number':key[1],'updated_at':iso(now-age)}
    assert s._narrow_empty_identity(TAIL,s._sources[TAIL]) is not None
    return s,now

def arm(s):
    s._tail_turns[POOL]=4
    s._routine_turn=0

def test_pool_cadence_preserves_reserved_other_turn(setup):
    s,now=setup
    assert [s._next_source(i) for i in range(4)]==[NORMAL]*4
    assert s._next_source(4)==OTHER
    cursor=s._preferred_cursor
    assert s._next_source(5)==TAIL
    assert s._preferred_cursor==cursor
    assert s._routine_followup_after is None
    assert not s._next_selected_routine_root
    assert s._next_source(6)==NORMAL
    assert s._tail_selected_url is None
    assert s.public_status()['seat_refresh_throughput']['section_aware_tail']['selected_last_300s']==1

def test_never_successful_root_not_bypassed(setup):
    s,now=setup;arm(s);s._source_last_success.pop(NORMAL)
    assert s._next_source(0)==NORMAL
    assert s._tail_turns[POOL]==4

@pytest.mark.parametrize('guard',['source_cooldown','manual','viewed','saved','review','recent_tail','missing_all','recent_success','class_cooldown'])
def test_existing_guards(setup,guard):
    s,now=setup;arm(s)
    if guard=='source_cooldown':s._source_retry_after[TAIL]=now+1000
    elif guard=='manual':s._manual_queue.append(NORMAL)
    elif guard=='viewed':s._interests[NORMAL]=now+1000
    elif guard=='saved':s._saved_interests[NORMAL]=now+1000
    elif guard=='review':s._inventory_retry_sources.add(NORMAL);s._inventory_retry_turns[POOL]=4
    elif guard=='recent_tail':s._tail_last_selected[TAIL]=now
    elif guard=='missing_all':s._missing_numbers_by_source[TAIL]=set(NUMBERS)
    elif guard=='recent_success':s._source_last_success[TAIL]=now
    elif guard=='class_cooldown':s._linked_modal_retry_after.update({(TAIL,n):now+1000 for n in NUMBERS})
    assert s._next_source(0)==NORMAL
    assert s._tail_selected_url is None


def test_tail_completed_counts_only_verified_sections(setup,monkeypatch):
    s,now=setup;arm(s);assert s._next_source(0)==TAIL
    fresh=('2273',NUMBERS[0]);s._records[fresh]['updated_at']=iso(now)
    stale_waitlist=('2273',NUMBERS[1]);old=s._records[stale_waitlist]['updated_at']
    parsed=_parsed(numbers=NUMBERS)
    parsed.options[1].status=SeatStatus.WAITLIST
    parsed.options[1].open_seats=0
    monkeypatch.setattr('classcatalog.seats.parse_course_info_page',lambda *a,**kw:parsed)
    monkeypatch.setattr('classcatalog.seats.find_class_number_actions',lambda *_:())
    class Client:
        calls=0
        def fetch_course_info_page(self,url):
            assert url==TAIL;self.calls+=1
            return NS(html='grid',canonical_url=url,expansion_count=0)
    c=Client();s._refresh_source(c,TAIL)
    assert c.calls==1
    assert s._records[stale_waitlist]['updated_at']==old
    m=s.public_status()['seat_refresh_throughput']
    assert m['section_aware_tail']['completed_last_300s']==1
    assert m['section_aware_tail']['productive_last_300s']==1
    assert m['section_aware_tail']['recovered_sections_last_300s']==len(NUMBERS)-2
    assert m['successful_course_pages_last_300s']==1


def test_modal_cap_and_oldest_first_with_viewed_priority(setup,monkeypatch):
    s,now=setup;arm(s);assert s._next_source(0)==TAIL
    for i,n in enumerate(NUMBERS):s._records[('2273',n)]['updated_at']=iso(now-(4+i)*86400)
    s._viewed_class_expirations[(TAIL,NUMBERS[0])]=now+1000
    monkeypatch.setattr('classcatalog.seats.find_class_number_actions',lambda *_:tuple(NS(class_number=n) for n in NUMBERS))
    monkeypatch.setattr('classcatalog.seats.parse_class_information_page',lambda number:NS(class_number=number,selected_tab_value='CA',seats_available=5,seat_capacity=20,seats_enrolled=15,status=SeatStatus.OPEN))
    class Client:
        def __init__(self):self.calls=[]
        def fetch_class_detail_tab_page(self,url,number,tab):
            assert url==TAIL and tab=='CA';self.calls.append(number);return NS(html=number)
    c=Client();updates={};rows={}
    s._refresh_linked_component_seats(c,NS(html='grid',canonical_url=TAIL),s._sources[TAIL],parsed_term_code='2273',cache_rows=rows,updates=updates,refreshed_at=iso(now))
    assert len(c.calls)==MAX_LINKED_SEAT_MODAL_LOOKUPS_PER_SOURCE
    assert c.calls==[NUMBERS[0],*reversed(NUMBERS[-3:])]
    assert len(rows)==len(updates)==4
