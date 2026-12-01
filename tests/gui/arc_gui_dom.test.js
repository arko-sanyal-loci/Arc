'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const dst = process.argv[2];
const served = fs.readFileSync(path.join(dst, 'index.html'), 'utf8');
const fixture = JSON.parse(fs.readFileSync(path.join(dst, 'http_fixture.json'), 'utf8'));
const inline = served.match(/<script>([\s\S]*?)<\/script>/)[1];
const calls = [];
const bubbles = [];
const jobs = [];
const noGpu = {available:false,timestamp:null,devices:[]};
const someGpu = {available:true,timestamp:1,devices:[
  {vendor:'Intel',name:'Fixture <GPU>',temperature_c:0,gpu_util_pct:null,
   memory_used_mb:null,memory_total_mb:null,power_draw_w:null, alerts:[]}
]};
let responseMode = 'success';
let telemetry = noGpu;
let capabilitiesMode = 'success';
class Element {
  constructor(id) {
    this.id=id; this.children=[]; this.attrs={}; this.value=''; this.textContent=''; this.style={};
    this.innerHTML=''; this.hidden=true; this.disabled=false; this.scrollHeight=1;
    this.outerHTML='<div id="empty-state">Make something with Arc</div>';
    this.classes=new Set();
    this.classList={add:x=>this.classes.add(x),remove:x=>this.classes.delete(x)};
  }
  appendChild(el) { this.children.push(el); }
  replaceChildren(...c) { this.children=c; }
  prepend(el) { this.children.unshift(el); }
  setAttribute(k,v) { this.attrs[k]=v; }
  addEventListener() {}
  focus() {}
  remove() {}
  after(el) { this.next=el; }
  querySelector(sel) { assert.strictEqual(sel,'.bubble'); if (this.bubble) bubbles.push(this.bubble); return this.bubble; }
  closest() { return this.row; }
}
const ids = new Map();
const byId = id => {
  if (!ids.has(id)) ids.set(id,new Element(id));
  return ids.get(id);
};
const doc = {getElementById:byId, createElement:()=>new Element('generated'),
             querySelectorAll:()=>[], querySelector:()=>null};
const enqueue = payload => ({
  ok: (payload.status??200)<400, status:payload.status??200, json:async()=>payload.body??payload
});
const fetch = async (url, opts) => {
  const payload = opts?.body ? JSON.parse(opts.body) : null;
  calls.push([url,payload]);
  switch(url) {
    case '/api/chat/capabilities':
      if(capabilitiesMode==='fail') throw new Error('not available');
      return enqueue(fixture.capabilities);
    case '/api/profiles': return enqueue({profiles:[]});
    case '/api/chat':
      if(responseMode==='http-error') return enqueue(fixture.unavailable);
      if(responseMode==='empty') return enqueue({content:'  '});
      return enqueue(fixture.reply);
    case '/api/gpu-telemetry': return enqueue(telemetry);
    default: throw new Error('Unexpected I/O: '+url);
  }
};
const shim = {document:doc, localStorage:{getItem:()=>null,setItem(){}}, fetch, setInterval(){}, console};
const ctx = vm.createContext(shim);
vm.runInContext(inline,ctx,{filename:'served-index.js'});
// The real application calls addBubble. In the DOM fixture only, emulate browser
// HTML parsing to create a linked bubble/row so receipt DOM behavior is asserted.
const originalCreate = doc.createElement;
doc.createElement = () => {
  const row=originalCreate();
  const b=new Element('bubble');
  row.bubble=b; b.row=row;
  return row;
};
const run = s => vm.runInContext(s,ctx);
const flush = () => new Promise(r=>setImmediate(r));

(async()=>{
  await flush();
  assert.equal(byId('tools-summary').textContent,'Chat tools · 5 reported');
  assert.equal(byId('tools-list').children.length,5);
  assert(!byId('tools-list').children.some(x=>x.textContent.toLowerCase().includes('browser')));
  byId('message-input').value=fixture.prompt;
  const sending=run('sendMessage()');
  assert.equal(byId('send-btn').disabled,true);
  assert.equal(byId('messages').attrs['aria-busy'],'true');
  await sending;
  let call=calls.find(x=>x[0]==='/api/chat');
  assert.deepStrictEqual(call[1],fixture.request);
  const reply=bubbles[1];
  assert(reply.innerHTML.includes('<strong>391</strong>'));
  assert(reply.innerHTML.includes('&lt;b&gt;fixture&lt;/b&gt;'));
  assert(reply.next.textContent.includes('Requested: LOCAL'));
  assert(reply.next.textContent.includes('Server reported route: LOCAL_INTEL'));
  assert(reply.next.textContent.includes('Server reported model: fixture-model'));
  assert(reply.next.textContent.includes('GPU: not attributed'));
  assert.equal(byId('chat-state').textContent,'Reply ready.');
  assert.equal(byId('send-btn').disabled,false);
  console.log('PASS served JS sends exact ASGI-tested REST request and renders real mocked calculator receipt safely');
  responseMode='http-error';
  byId('message-input').value='Try one more calculation';
  await run('sendMessage()');
  assert.equal(byId('chat-state').textContent,'Request did not complete.');
  assert.equal(byId('message-input').value,'Try one more calculation');
  assert.equal(byId('send-btn').disabled,false);
  assert(calls.at(-1)[1].messages[1].content.includes('391'));
  responseMode='empty';
  await run('sendMessage()');
  assert.equal(byId('chat-state').textContent,'Request did not complete.');
  assert.equal(byId('message-input').value,'Try one more calculation');
  console.log('PASS pending/reply, 503 and empty-result states; failed prompt remains available without auto-retry');
  run('toggleTelemetry()');
  await flush();
  assert.equal(byId('gpu-summary').textContent,'Not reported');
  telemetry=someGpu;
  run('pollTelemetry()');
  await flush();
  assert.equal(byId('gpu-summary').textContent,'1 detected');
  assert(byId('telemetry-content').innerHTML.includes('GPU: Unavailable'));
  assert(byId('telemetry-content').innerHTML.includes('Temp: 0°C'));
  assert(byId('telemetry-content').innerHTML.includes('Fixture &lt;GPU&gt;'));
  capabilitiesMode='fail';
  await run('loadCapabilities()');
  assert.equal(byId('tools-summary').textContent,'Chat tools · unknown');
  assert.equal(byId('tools-list').children.length,0);
  run('newChat()');
  assert.equal(byId('chat-state').textContent,'Ready to compose.');
  assert.equal(run('committedTurns.length'),0);
  assert(calls.every(c=>c[0]!=='/api/health'));
  console.log('PASS unknown inventory clears old entries; GPU status distinguishes unreported from measured zero; reset clears thread');
})().catch(e=>{console.error(e);process.exitCode=1;});
