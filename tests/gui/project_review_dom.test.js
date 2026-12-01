'use strict';
const cp = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const python = process.env.PYTHON || 'python';
const ORIGIN = 'https://127.0.0.1:7860';
const directory = fs.mkdtempSync(path.join(os.tmpdir(),'arc-ui-review-'));
const clientFiles = __dirname;
const live = new Set();

function bridge(filename, enabled = true) {
  const worker = cp.spawn(python, ['-u',path.join(clientFiles,'project_review_asgi.py'),
    path.join(directory,filename), enabled ? 'enabled' : 'disabled'], {stdio:['pipe','pipe','inherit']});
  live.add(worker);
  worker.on('exit', () => live.delete(worker));
  const output = readline.createInterface({input:worker.stdout})[Symbol.asyncIterator]();
  async function take() { const l = await output.next(); assert(!l.done,'fixture exited'); return JSON.parse(l.value); }
  const ready = take();
  async function send(payload) {
    await ready;
    worker.stdin.write(JSON.stringify(payload)+'\n');
    return take();
  }
  return {ready, send, stop: () => new Promise(done => {
    worker.once('exit', done);
    worker.stdin.end();
  })};
}

class Element {
  constructor(tag = '') {
    this.tag=tag; this.children=[]; this.value=''; this.checked=false; this.hidden=false;
    this.disabled=false; this.style={}; this.attrs={}; this.scrollHeight=2; this.outerHTML='<div>empty</div>';
    this.textContent=''; this.className=''; this.classList={add(){},remove(){}};
  }
  get childElementCount() { return this.children.length; }
  set innerHTML(value) {
    this.markup=value;
    if (this.className.startsWith('message ')) {
      this.bubble=new Element('bubble');
      this.bubble.row=this;
    }
  }
  get innerHTML() { return this.markup; }
  appendChild(el) { this.children.push(el); el.parent=this; }
  prepend(el) { this.children.unshift(el); el.parent=this; }
  replaceChildren(...el) { this.children=[]; el.forEach(x=>this.appendChild(x)); }
  setAttribute(k,v) { this.attrs[k]=v; }
  addEventListener() {}
  focus() {}
  remove() { this.removed=true; if (this.parent) this.parent.children=this.parent.children.filter(x=>x!==this); }
  after(el) { this.followedBy=el; }
  querySelector(sel) { assert.equal(sel,'.bubble'); return this.bubble; }
  closest(sel) { assert.equal(sel,'.message'); return this.row; }
}

async function bootDOM(server) {
  const page = await server.send({path:'/'});
  assert.equal(page.status,200);
  assert(page.body.includes('Project memory · review only'));
  const script=page.body.match(/<script>([\s\S]*?)<\/script>/)[1];
  const elements=new Map(), requests=[], pending=[], httpReceipts=[];
  const byId=id=>{
    if (!elements.has(id)) { const el=new Element(id); el.hidden=['project-review','project-review-mode'].includes(id); elements.set(id,el); }
    return elements.get(id);
  };
  const doc={getElementById:byId,createElement:tag=>new Element(tag),querySelector:()=>null,
    querySelectorAll:()=>byId('messages').children.filter(x=>x.className==='message user').map(x=>x.bubble)};
  const storageWrites=[];
  const context=vm.createContext({document:doc,localStorage:{getItem:()=>null,setItem:(...x)=>storageWrites.push(x)},
    fetch:(path, opts={})=>{
      const req={path,method:opts.method,headers:opts.headers,body:opts.body,browser:true};
      requests.push(req);
      const awaited=server.send(req).then(r=>{
        // HTTP layer captures headers outside the JS context. The page sees no Set-Cookie.
        httpReceipts.push({path, ...r});
        return {ok:r.status<400,status:r.status,json:async()=>r.body};
      });
      pending.push(awaited);
      return awaited;
    },
    setInterval(){}, window:{addEventListener(){}}, console, URL, TextEncoder});
  vm.runInContext(script,context,{filename:'real-served-arc.js'});
  await Promise.all(pending);
  await new Promise(resolve=>setImmediate(resolve));
  const run=code=>vm.runInContext(code,context);
  async function unlock(code) {
    byId('project-review-code').value=code;
    await run('unlockProjectReview()');
    assert.equal(byId('project-review-code').value,'');
    assert.equal(byId('project-memory-on').checked,false);
  }
  async function ask(question, memory) {
    byId('project-memory-on').checked=memory;
    run('changeProjectMemory()');
    byId('message-input').value=question;
    await run('sendMessage()');
    return byId('messages').children.at(-1);
  }
  return {byId,run,unlock,ask,requests,storageWrites,httpReceipts};
}

function source(row) {
  assert.equal(row.children[0].tag,'details');
  return row.children[0].children[1].children[0].children[0].href;
}

(async()=>{
  const writer=cp.spawnSync(python,[path.join(clientFiles,'project_review_writer.py'),directory],{stdio:'inherit'});
  assert.equal(writer.status,0);
  let noEnable=bridge('snapshot-v1.sqlite',false);
  const absent=await bootDOM(noEnable);
  assert.equal(absent.byId('project-review').hidden,true);
  assert.equal((await noEnable.send({meta:true})).calls,0);
  await noEnable.stop();
  const first=bridge('snapshot-v1.sqlite');
  const hello1=await first.ready;
  const dom=await bootDOM(first);
  assert.equal(dom.byId('project-review-state').textContent,'Memory Off');
  const denied=await first.send({path:'/api/project-review/chat',method:'POST',
    browser:true,headers:{'Content-Type':'application/json'},body:'{"message":"unauthenticated"}'});
  assert.equal(denied.status,403);
  assert.equal((await first.send({meta:true})).calls,0);
  await dom.unlock(hello1.operator_code);
  assert.equal(dom.byId('project-review-mode').hidden,false);
  assert.equal(dom.byId('project-review-state').textContent,'Memory Off');
  const unlockHTTP=dom.httpReceipts.find(r=>r.path.endsWith('/unlock'));
  assert.equal(unlockHTTP.cache,'no-store');
  assert.deepEqual(unlockHTTP.body,{active:true});
  for (const attr of ['HttpOnly','Secure','SameSite=strict','Path=/','Max-Age=900']) assert(unlockHTTP.set_cookie.includes(attr),attr);
  const originalCookie=unlockHTTP.set_cookie.split(';')[0];
  assert(originalCookie.startsWith('__Host-arc-project-review='));
  assert(!dom.requests.some(r=>r.headers?.Authorization || r.headers?.Cookie));
  const old=await dom.ask('Synthetic private question',true);
  assert.equal(old.bubble.textContent,'Synthetic fixture read 28 days. <b>literal</b>');
  assert.equal(source(old),'https://example.com/synthetic/old#v28');
  const oldEvidence=old.children[0].children[1].children[0];
  assert(oldEvidence.children[1].textContent.startsWith('Version '));
  assert.equal(dom.run('committedTurns.length'),0);
  assert.equal(dom.storageWrites.length,0);
  assert.equal((await first.send({meta:true})).calls,1);
  const replay=await first.send({path:'/api/project-review/unlock',method:'POST',browser:true,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({code:hello1.operator_code})});
  assert.equal(replay.status,403);
  const crossOrigin=await first.send({path:'/api/project-review/chat',method:'POST',
    headers:{'Content-Type':'application/json',Origin:'https://untrusted.invalid','Sec-Fetch-Site':'cross-site'},
    body:'{"message":"foreign request"}'});
  assert.equal(crossOrigin.status,403);
  assert.equal((await first.send({meta:true})).calls,1);
  await first.stop();

  const second=bridge('snapshot-v2.sqlite');
  const hello2=await second.ready;
  assert.notEqual(hello1.pid,hello2.pid);
  assert.notEqual(hello1.operator_code,hello2.operator_code);
  const correctedDOM=await bootDOM(second);
  assert.equal(correctedDOM.byId('project-review-state').textContent,'Memory Off');
  const staleCookie=await second.send({path:'/api/project-review/chat',method:'POST',
      headers:{'Content-Type':'application/json',Origin:ORIGIN,'Sec-Fetch-Site':'same-origin',Cookie:originalCookie},
      body:'{"message":"stale cookie"}'});
  assert.equal(staleCookie.status,403);
  assert.equal((await second.send({meta:true})).calls,0);
  await correctedDOM.unlock(hello1.operator_code);
  assert.equal(correctedDOM.byId('project-review-mode').hidden,true);
  await correctedDOM.unlock(hello2.operator_code);
  const corrected=await correctedDOM.ask('Synthetic private question',true);
  assert.equal(corrected.bubble.textContent,'Synthetic fixture read 12 days. <b>literal</b>');
  assert.equal(source(corrected),'https://example.com/synthetic/corrected#v12');
  const correctedEvidence=corrected.children[0].children[1].children[0];
  assert(correctedEvidence.children[1].textContent.endsWith('corrected record'));
  assert.notEqual(oldEvidence.children[1].textContent.split(' ')[1],correctedEvidence.children[1].textContent.split(' ')[1]);
  assert.equal(correctedDOM.run('committedTurns.length'),0);
  const reviewBefore=(await second.send({meta:true})).calls;
  await correctedDOM.ask('Ordinary off question',false);
  assert.equal(corrected.removed,true);
  const off=await second.send({meta:true});
  assert.equal(off.calls,reviewBefore);
  assert.equal(off.paths.at(-1),'/api/chat');
  const latest=JSON.stringify(off.payloads.at(-1));
  assert(!latest.includes('Synthetic private question'));
  assert(!latest.includes('corrected'));
  assert(latest.includes('Ordinary off question'));
  assert.equal(correctedDOM.storageWrites.length,0);
  await correctedDOM.run('lockProjectReview()');
  const afterLock=await second.send({path:'/api/project-review/chat',method:'POST',
     browser:true,headers:{'Content-Type':'application/json'},body:'{"message":"locked"}'});
  assert.equal(afterLock.status,403);
  assert.equal((await second.send({meta:true})).calls,reviewBefore);
  await second.stop();
  console.log('PASS actual served chat JS over ASGI: Off by default, old 28 + source, process restart, fresh unlock, corrected 12 + versioned source, then Off with zero recall and no private carryover; cross-origin, code replay and revoked cookie denied.');
})().catch(e=>{ console.error(e); process.exitCode=1; }).finally(()=>{
  for(const worker of live) worker.kill();
  fs.rmSync(directory,{recursive:true,force:true});
});
