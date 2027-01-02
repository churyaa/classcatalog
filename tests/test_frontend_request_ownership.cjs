// Deterministic tests of the actual app functions with controlled promises/timers.
// Run: node tests/test_frontend_request_ownership.cjs src/classcatalog/static/app.js
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(process.argv[2] || 'src/classcatalog/static/app.js', 'utf8');
function extract(start, end) {
  const a=source.indexOf(start), b=source.indexOf(end,a+start.length);
  assert.ok(a>=0 && b>a, `Missing function boundaries: ${start}`);
  return source.slice(a,b);
}
const code = extract('const state = {','const themeCookieName')
  + extract('async function pollSeatData() {','function startSeatPolling() {')
  + extract('function goToPage(page) {','function openPageJumpInput(')
  + extract('async function loadCourses(','function ensureTimeResetButtons()');
function deferred() {let resolve,reject; const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject};}
function harness(){
  let timerId=0, query='old', status=async()=>{}, favorites=async()=>{}, schedule=async()=>{};
  const timers=new Map(), frames=[], rendered=[], requests=[], calls=[], loading={hidden:true},error={hidden:true,textContent:''};
  const win={location:{hash:''},setTimeout(fn,ms){const id=++timerId;timers.set(id,fn);return id},clearTimeout(id){timers.delete(id)},requestAnimationFrame(fn){frames.push(fn)},matchMedia(){return {matches:false}},scrollY:0,scrollTo(){calls.push('scroll')}};
  const context=vm.createContext({AbortController, URLSearchParams, window:win,
    document:{querySelector(sel){if(sel==='#loading')return loading;if(sel==='#error')return error;return {getBoundingClientRect(){return {top:10,height:10}}}}},
    buildParams(page){return new URLSearchParams({q:query,page:String(page)})},renderActiveFilters(){},
    renderCourses(data){rendered.push(data);},setPaginationDisabled(value){calls.push(['pagination',value]);},safeErrorMessage(e){return String(e.message)},
    fetchJson(url,{signal}){const d=deferred();requests.push({...d,url,signal});return d.promise},
    loadSeatRefreshStatus(){calls.push('status');return status()},refreshScheduleSeats(){calls.push('schedule');return schedule()},refreshFavoritesSeats(){calls.push('favorites');return favorites()}});
  vm.runInContext(code+'\nglobalThis.api={state,loadCourses,scheduleLoad,pollSeatData,goToPage};',context);
  return { ...context.api, win, requests, rendered, calls, loading,error,timers,frames,
    query(v){query=v}, status(v){status=v}, favorites(v){favorites=v}, schedule(v){schedule=v},
    flushTimer(){const entries=[...timers];timers.clear();for(const [,f] of entries)f()},
  };
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const tests=[];function test(name,fn){tests.push([name,fn])}
test('latest foreground response owns render',async()=>{const h=harness();const a=h.loadCourses();h.query('new');const b=h.loadCourses();assert.ok(h.requests[0].signal.aborted);h.requests[1].resolve('new');await b;h.requests[0].resolve('old');await a;assert.deepEqual(h.rendered,['new']);assert.equal(h.state.controller,null);assert.equal(h.loading.hidden,true)});
test('old non-abort rejection cannot show error',async()=>{const h=harness();const a=h.loadCourses();const b=h.loadCourses();h.requests[1].resolve('new');await b;h.requests[0].reject(Error('stale'));await a;assert.equal(h.error.hidden,true)});
test('debounce invalidates in-flight response immediately',async()=>{const h=harness();const a=h.loadCourses();h.query('new');h.scheduleLoad();assert.ok(h.requests[0].signal.aborted);h.requests[0].resolve('old');await a;assert.deepEqual(h.rendered,[]);h.flushTimer();assert.equal(h.state.debounceTimer,null);assert.equal(h.requests.length,2);assert.match(h.requests[1].url,/q=new/);h.requests[1].resolve('new');await tick();assert.deepEqual(h.rendered,['new'])});
test('quiet refresh skips pending filter debounce',async()=>{const h=harness();h.scheduleLoad();await h.loadCourses({quiet:true});assert.equal(h.requests.length,0);h.flushTimer();h.requests[0].resolve('new');await tick();assert.deepEqual(h.rendered,['new'])});
test('quiet refresh skips active request',async()=>{const h=harness();const a=h.loadCourses();await h.loadCourses({quiet:true});assert.equal(h.requests.length,1);assert.equal(h.requests[0].signal.aborted,false);h.requests[0].resolve('active');await a});
test('foreground supersedes quiet request',async()=>{const h=harness();const a=h.loadCourses({quiet:true});const b=h.loadCourses();assert.ok(h.requests[0].signal.aborted);h.requests[0].resolve('quiet');await a;assert.equal(h.loading.hidden,false);h.requests[1].resolve('foreground');await b;assert.deepEqual(h.rendered,['foreground']);assert.equal(h.loading.hidden,true)});
test('debounce coalesces input and resets page one',async()=>{const h=harness();h.state.page=3;h.state.totalPages=5;h.query('one');h.scheduleLoad();h.query('two');h.scheduleLoad();h.goToPage(4);assert.equal(h.timers.size,1);assert.equal(h.requests.length,0);h.flushTimer();assert.match(h.requests[0].url,/q=two&page=1/);h.requests[0].resolve('two');await tick()});
test('current non-abort failure remains visible',async()=>{const h=harness();const a=h.loadCourses();h.requests[0].reject(Error('current'));await a;assert.equal(h.error.hidden,false);assert.equal(h.error.textContent,'current');assert.equal(h.state.controller,null);assert.equal(h.loading.hidden,true)});
test('obsolete scroll callback is suppressed',async()=>{const h=harness();const a=h.loadCourses({scrollToResults:true});h.requests[0].resolve('old');await a;assert.equal(h.frames.length,1);h.scheduleLoad();h.frames[0]();assert.ok(!h.calls.includes('scroll'))});
test('current scroll callback still works',async()=>{const h=harness();const a=h.loadCourses({scrollToResults:true});h.requests[0].resolve('current');await a;h.frames[0]();assert.ok(h.calls.includes('scroll'))});
test('poll is single-flight through status and search',async()=>{const h=harness();const d=deferred();h.status(()=>d.promise);const a=h.pollSeatData();await h.pollSeatData();assert.equal(h.calls.filter(x=>x==='status').length,1);d.resolve();await tick();assert.equal(h.requests.length,1);await h.pollSeatData();assert.equal(h.requests.length,1);h.requests[0].resolve('quiet');await a;assert.equal(h.state.seatPollInFlight,false);const b=h.pollSeatData();await tick();assert.equal(h.requests.length,2);h.requests[1].resolve('next');await b});
test('poll releases guard on failure',async()=>{const h=harness();h.status(async()=>{throw Error('fail')});await assert.rejects(h.pollSeatData(),/fail/);assert.equal(h.state.seatPollInFlight,false);h.win.location.hash='#admin';h.status(async()=>{});await h.pollSeatData();assert.equal(h.requests.length,0)});
test('poll preserves schedule and favorite refresh',async()=>{const h=harness();h.win.location.hash='#favorites';h.state.scheduleDrawerOpen=true;await h.pollSeatData();assert.deepEqual(h.calls,['status','schedule','favorites']);assert.equal(h.requests.length,0);assert.equal(h.state.seatPollInFlight,false)});
test('poll reads current route after status',async()=>{const h=harness();const d=deferred();h.status(()=>d.promise);const a=h.pollSeatData();h.win.location.hash='#favorites';d.resolve();await a;assert.deepEqual(h.calls,['status','favorites']);assert.equal(h.requests.length,0)});
test('poll does not start search during debounce after status',async()=>{const h=harness();const d=deferred();h.status(()=>d.promise);const a=h.pollSeatData();h.scheduleLoad();d.resolve();await a;assert.equal(h.requests.length,0);assert.equal(h.state.seatPollInFlight,false)});
const watchdog=setTimeout(()=>{console.error('Frontend test suite did not finish');process.exit(1)},10000);
(async()=>{for(const [name,fn] of tests){await fn();console.log('PASS '+name)}console.log(`${tests.length} frontend request-ownership tests passed`);})().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>clearTimeout(watchdog));
