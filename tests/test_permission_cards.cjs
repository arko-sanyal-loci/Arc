// Isolated Node mocks only: never opens a browser, device, socket or notification.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const root = path.join(__dirname, '..');
class Element {
  constructor(tag='div') { this.tag=tag; this.children=[]; this.events={}; this.isConnected=true; this.disabled=false; this.checked=false; this.value=''; this.state='inactive'; }
  set innerHTML(value) { this.html=value; this.parts={}; for (const name of ['choices','allow','cancel','feedback']) this.parts[`[data-${name}]`]=new Element(name); this.parts['[data-allow]'].disabled=true; }
  querySelector(s) { return this.parts[s]; }
  setAttribute() {}
  append(...items) { this.children.push(...items); }
  appendChild(item) { this.append(item); }
  addEventListener(name, fn) { (this.events[name] ||= []).push(fn); }
  fire(name) { for (const fn of this.events[name] || []) fn({preventDefault(){}}); }
  focus() {}
  showModal() { this.open=true; }
  close() { this.open=false; this.fire('close'); }
  remove() { this.isConnected=false; }
}
function harness() {
  const window = new Element();
  const document={head:new Element(), body:new Element(), activeElement:new Element(), createElement:tag=>new Element(tag), createTextNode:text=>({text})};
  let mediaCalls=0, permissionCalls=0, published=0;
  const tracks=[new Element('audio'),new Element('video')];
  for (const track of tracks) track.stop=()=>{ track.stopped=true; };
  const stream={getTracks:()=>tracks,active:true};
  let media=async()=>stream;
  class Notification extends Element {
    static permission='granted';
    static async requestPermission() { permissionCalls++; return 'granted'; }
    constructor(title, options) { super(); published++; this.title=title; this.options=options; }
    close() { this.closed=true; this.fire('close'); }
  }
  window.Notification=Notification;
  const context=vm.createContext({window,document,DOMException,Notification,navigator:{mediaDevices:{getUserMedia:constraints=>{mediaCalls++; return media(constraints);}}}});
  vm.runInContext(fs.readFileSync(path.join(root,'app/static/permission_cards.js'),'utf8'),context);
  return {window,document,context,tracks,stream,api:window.ArcPermissions,setMedia:fn=>media=fn,counts:()=>({mediaCalls,permissionCalls,published}),dialog:()=>document.body.children.at(-1)};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function check(dialog,index=0) { const box=dialog.querySelector('[data-choices]').children[index].children[0]; box.checked=true; box.fire('change'); }
function approve(dialog) { dialog.querySelector('[data-allow]').fire('click'); }

test('default, partial video or denied saving choice, Escape and cancel never acquire devices',async()=>{
  const h=harness();
  let result=h.api.capture('video').catch(e=>e.name);
  assert.equal(h.counts().mediaCalls,0);
  assert.equal(h.dialog().querySelector('[data-allow]').disabled,true);
  approve(h.dialog()); await tick(); assert.equal(h.counts().mediaCalls,0);
  check(h.dialog()); approve(h.dialog()); await tick(); assert.equal(h.counts().mediaCalls,0);
  check(h.dialog(),1); approve(h.dialog()); await tick(); assert.equal(h.counts().mediaCalls,0);
  assert.equal(h.dialog().querySelector('[data-allow]').disabled,true);
  h.dialog().fire('cancel'); assert.equal(await result,'AbortError');
  result=h.api.capture('audio').catch(e=>e.name);
  h.dialog().querySelector('[data-cancel]').fire('click');
  assert.equal(await result,'AbortError'); assert.equal(h.counts().mediaCalls,0);
});
test('video acquires both only after both choices; revocation stops all tracks',async()=>{
  const h=harness(); let constraints;
  h.setMedia(async value=>{constraints=value;return h.stream;});
  const result=h.api.capture('video');check(h.dialog());check(h.dialog(),1);check(h.dialog(),2);approve(h.dialog());
  assert.equal(await result,h.stream);assert.deepEqual(JSON.parse(JSON.stringify(constraints)),{audio:true,video:true});
  h.tracks[0].fire('ended');assert.ok(h.tracks.every(t=>t.stopped));
});
test('concurrent request, page exit and late browser grants fail closed',async()=>{
  const h=harness(); const first=h.api.capture('video').catch(e=>e.name);
  const second=h.api.capture('audio').catch(e=>e.name);
  assert.equal(await first,'AbortError');
  let grant;h.setMedia(()=>new Promise(resolve=>grant=resolve));
  check(h.dialog());check(h.dialog(),1);approve(h.dialog());await tick();
  assert.equal(h.counts().mediaCalls,1);
  h.window.fire('pagehide');grant(h.stream);
  assert.equal(await second,'AbortError');assert.ok(h.tracks.every(t=>t.stopped));
});
test('microphone-only is explicit and each session asks afresh',async()=>{
  const h=harness();let constraints;h.setMedia(async value=>{constraints=value;return h.stream;});
  const result=h.api.capture('audio');assert.equal(h.dialog().querySelector('[data-choices]').children.length,2);
  check(h.dialog());approve(h.dialog());await tick();assert.equal(h.counts().mediaCalls,0);
  check(h.dialog(),1);approve(h.dialog());await result;assert.equal(constraints.video,false);
  const next=h.api.capture('audio').catch(e=>e.name);
  assert.ok(h.tracks.every(t=>t.stopped));assert.equal(h.dialog().querySelector('[data-allow]').disabled,true);
  h.api.cancel();assert.equal(await next,'AbortError');
});
test('notifications require a fresh card despite browser grant, publish generic text, clear on exit',async()=>{
  const h=harness();assert.equal(h.api.notifyGeneric(),null);
  const denied=h.api.requestNotifications();h.dialog().fire('cancel');assert.equal(await denied,false);assert.equal(h.counts().permissionCalls,0);
  const accepted=h.api.requestNotifications();check(h.dialog());approve(h.dialog());assert.equal(await accepted,true);
  const notice=h.api.notifyGeneric();assert.equal(notice.title,'Arc task status');assert.equal(notice.options.body,'A task status update is available. Open Arc to review.');
  h.window.fire('pagehide');assert.ok(notice.closed);assert.equal(h.api.notifyGeneric(),null);
});
test('unsupported modal support makes zero device calls',async()=>{
  const h=harness();h.document.createElement=tag=>{const el=new Element(tag);el.showModal=undefined;el.close=undefined;return el;};
  await assert.rejects(h.api.capture('audio'),{name:'AbortError'});assert.equal(h.counts().mediaCalls,0);
});

test('recording Stop releases tracks before pending upload and blocks late capture',async()=>{
  const ids={};for(const id of ['token','profile','consent','source','status','start','stop'])ids[id]=new Element();
  ids.token.value='a'.repeat(32);ids.profile.value='owner';ids.consent.value='consent';ids.source.value='audio';
  const window=new Element();const document={getElementById:id=>ids[id],createElement:()=>new Element()};
  let acquiredResolve,uploadResolve;let tracksStopped=false,cancelled=0;
  const tracks=[{stop(){tracksStopped=true;},addEventListener(){}}];
  const stream={getTracks:()=>tracks,active:true};
  window.ArcPermissions={capture:()=>new Promise(resolve=>acquiredResolve=resolve),cancel(){cancelled++;}};
  class MediaRecorder {static isTypeSupported(){return true;}constructor(){this.state='inactive';}start(){this.state='recording';}stop(){this.state='inactive';this.ondataavailable({data:new Blob(['test'])});queueMicrotask(()=>this.onstop());}}
  const context=vm.createContext({window,document,navigator:{mediaDevices:{}},MediaRecorder,Blob,File,FormData,Date,setTimeout:()=>1,clearTimeout(){},queueMicrotask,fetch:async url=>url==='/api/profiles'?{json:async()=>({profiles:[]})}:new Promise(resolve=>uploadResolve=()=>resolve({ok:true,json:async()=>({asset:{id:'id'}})}))});
  vm.runInContext(fs.readFileSync(path.join(root,'app/static/private_record.js'),'utf8'),context);
  ids.start.fire('click');acquiredResolve(stream);await tick();
  ids.stop.fire('click');assert.ok(tracksStopped);assert.ok(cancelled);await tick();assert.ok(uploadResolve);assert.equal(ids.start.disabled,true);
  uploadResolve();await tick();assert.equal(ids.start.disabled,false);assert.match(ids.status.textContent,/Stopped/);
  ids.token.value='a'.repeat(32);tracksStopped=false;ids.start.fire('click');ids.stop.fire('click');await tick();acquiredResolve(stream);await tick();
  assert.ok(tracksStopped);assert.equal(vm.runInContext('active',context),false);
});
