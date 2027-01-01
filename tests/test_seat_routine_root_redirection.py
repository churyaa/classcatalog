"""Offline integration tests of guarded routine-root substitution."""
import time
from types import SimpleNamespace as NS
import pytest
from classcatalog.repository import CourseRepository
from classcatalog.seats import SeatRefreshService
from test_seat_empty_recovery import _service

BASE='https://cmsweb.cms.sdsu.edu/psc/CSDPRD/EMPLOYEE/SA/c/SSR_STUDENT_FL.'
CONTEXT=('Spring 2027','2273','HIST')

def url(crse,component='SSR_CRSE_INFO_FL'):
    return f'{BASE}{component}.GBL?Page={component}&STRM=2273&CRSE_ID={crse}&CRSE_OFFER_NBR=1&ACAD_CAREER=UGRD'

A,B=url('037075'),url('037076')

def fixture(tmp_path,monkeypatch):
    monkeypatch.setenv('CLASSCATALOG_SEAT_REUSE_SUBJECT_SESSION','1')
    base=_service(tmp_path).repository.sections[0]
    sections=tuple(base.model_copy(update={'id':f'root-{i}','source_url':u,'course_code':code,
        'catalog_number':code.split()[-1],'crse_id':crse,'schedule_number':num})
        for i,(u,code,crse,num) in enumerate([(A,'HIST 110','037075','11310'),(B,'HIST 111','037076','11311')]))
    s=SeatRefreshService(CourseRepository(sections),cache_path=tmp_path/'root.json',
        instructor_cache_path=tmp_path/'inst.json',preferred_term='Spring 2027',request_delay_seconds=0)
    hit=NS(course_code='HIST 111',term=CONTEXT[0],term_code=CONTEXT[1],subject=CONTEXT[2],
           crse_id='037076',crse_offer_nbr='1',acad_career='UGRD',section_count=1,
           detail_url=url('037076','SSR_CS_WRAP_FL'))
    pages=NS(term=CONTEXT[0],term_code=CONTEXT[1],subject=CONTEXT[2],exact_facet_applied=True,verified_absent=False)
    result=NS(term=CONTEXT[0],term_code=CONTEXT[1],subject=CONTEXT[2],complete=True,
              filtered_result_cap_warning=False,courses=[hit])
    class Client:
        public_session_generation=1
        preparations=0
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def bootstrap(self): pass
        def rehydrate_subject_context(self,**kw):
            self.preparations+=1; self.public_session_generation+=1; return pages
        def parse_subject_pages(self,p): return result
    c=Client()
    return s,c,pages,result,hit

def prime(s,c,pages):
    assert s._next_source(0)==A
    assert s._next_selected_routine_root
    s._worker_context_affinity=CONTEXT
    s._recent_fresh_subject=(c,CONTEXT,c.public_session_generation,time.monotonic(),pages)

def test_real_selection_and_no_false_success(tmp_path,monkeypatch):
    s,c,p,r,h=fixture(tmp_path,monkeypatch); prime(s,c,p)
    assert s._redirect_routine_root(c,A,CONTEXT)==B
    assert s._routine_followup_after[0]==B
    assert s._routine_turn==1
    assert not s._records and not s._source_last_success and not s._source_last_attempt
    assert not s._source_retry_after and not s._missing_numbers_by_source and not s._unlisted_numbers_by_source
    assert s._routine_root_bypassed=={A}
    assert s.public_status()['seat_refresh_throughput']['routine_root_redirection']['redirects_last_300s']==1
    s._routine_followup_after=(A,time.time())
    assert s._redirect_routine_root(c,A,CONTEXT)==A

@pytest.mark.parametrize('guard',['stale','generation','capped','incomplete','wrong_term','wrong_url','wrong_career','duplicate','review','manual','viewed','saved','cooldown','already_proven'])
def test_real_guards(tmp_path,monkeypatch,guard):
    s,c,p,r,h=fixture(tmp_path,monkeypatch); prime(s,c,p)
    if guard=='stale': s._recent_fresh_subject=(c,CONTEXT,c.public_session_generation,time.monotonic()-61,p)
    elif guard=='generation': c.public_session_generation+=1
    elif guard=='capped': r.filtered_result_cap_warning=True
    elif guard=='incomplete': r.complete=False
    elif guard=='wrong_term': r.term_code='2275'
    elif guard=='wrong_url': h.detail_url=h.detail_url.replace('2273','2275')
    elif guard=='wrong_career': h.acad_career='GRAD'
    elif guard=='duplicate': r.courses.append(h)
    elif guard=='review': s._inventory_retry_sources.add(B)
    elif guard=='manual': s._manual_queue.append(B)
    elif guard=='viewed': s._interests[B]=time.time()+600
    elif guard=='saved': s._saved_interests[A]=time.time()+600
    elif guard=='cooldown': s._source_retry_after[B]=time.time()+600
    elif guard=='already_proven': r.courses.append(NS(**{**vars(h),'course_code':'HIST 110','crse_id':'037075','detail_url':url('037075','SSR_CS_WRAP_FL')}))
    assert s._redirect_routine_root(c,A,CONTEXT)==A
    assert not s._routine_root_bypassed
    assert not s._records and not s._source_last_success

def test_worker_reuses_context_and_attempts_original(tmp_path,monkeypatch):
    s,c,p,r,h=fixture(tmp_path,monkeypatch); s._session_factory=lambda:c
    attempted=[]
    original_next=s._next_source
    selections=0
    def bounded_next(iteration):
        nonlocal selections
        selections+=1
        if selections>3:
            s._stop.set()
            return None
        return original_next(iteration)
    monkeypatch.setattr(s,'_next_source',bounded_next)
    def refresh(client,source_url):
        attempted.append(source_url)
        s._source_last_success[source_url]=time.time()
        s._source_last_attempt[source_url]=time.time()
        s._successful_sources+=1
        if len(attempted)>=2: s._stop.set()
    monkeypatch.setattr(s,'_refresh_source',refresh)
    s._run()
    assert attempted==[B,A]
    assert c.preparations==1
    assert not s._routine_root_bypassed
    assert s._routine_turn==2
