const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const s=fs.readFileSync(process.argv[2],'utf8');
const fn=s.slice(s.indexOf('function appendTextDraft('),s.indexOf('function buildMessages('));
let created=[],clicked=0,blob=null;
function elem(tag){return {tag,children:[],handlers:{},style:{},append(...c){this.children.push(...c)},
 appendChild(c){this.children.push(c)},addEventListener(k,h){this.handlers[k]=h},click(){clicked++}}}
const ctx={document:{createElement(t){const e=elem(t);created.push(e);return e}},Blob,TextEncoder,URL:{
 createObjectURL(b){blob=b;return 'blob:fixture';},revokeObjectURL(){}},setTimeout(f){f()}};
vm.createContext(ctx);
vm.runInContext(fn,ctx);
const container=elem('article');
ctx.appendTextDraft(container,'<script>inert</script>');
assert.equal(container.children.length,1);
const children=container.children[0].children;
assert.equal(children[1].textContent,'<script>inert</script>');
assert.equal(clicked,0);
children[2].handlers.click();
assert.equal(clicked,1);
assert.equal(created.at(-1).download,'arc-draft.txt');
assert.equal(blob.type,'text/plain;charset=utf-8');
ctx.appendTextDraft(container,'a'.repeat(6145));
assert.equal(container.children.length,1);
(async()=>{assert.equal(await blob.text(),'<script>inert</script>');console.log('GUI draft: literal text, explicit save, fixed name and size limit verified in Node DOM fixture.');})().catch(e=>{console.error(e);process.exitCode=1});
