'use strict';
const el = id => document.getElementById(id);
let channel='general', cursor=0, generation=0, unread=0, pending=null, sending=false;
try { el('sender').value=localStorage.getItem('arc-comms-name') || ''; } catch (_) {}
async function api(url,body){
  const response=await fetch(url,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await response.json(); if(!response.ok) throw new Error(data.error || 'Request failed'); return data;
}
function channels(names){
  el('channels').replaceChildren();
  for(const name of [...new Set([...names,channel])]){
    const button=document.createElement('button');button.textContent='# '+name;
    button.setAttribute('aria-current',String(name===channel));button.onclick=()=>openChannel(name);el('channels').append(button);
  }
}
function openChannel(name){
  channel=name;cursor=0;generation++;unread=0;
  el('channel-title').textContent='# '+name;el('messages').replaceChildren();
  document.title='Arc Communications'; poll();
}
async function poll(){
  const version=generation, requestedCursor=cursor;
  try{
    const data=await api('/api/comms?channel='+encodeURIComponent(channel)+'&after='+cursor);
    if(version!==generation || requestedCursor!==cursor) return;
    const box=el('messages'), atBottom=box.scrollHeight-box.scrollTop-box.clientHeight<80;
    for(const item of data.messages){
      const row=document.createElement('article');row.className='message';
      const sender=document.createElement('strong');sender.textContent=item.sender;
      const time=document.createElement('time');time.dateTime=new Date(item.created_at*1000).toISOString();time.textContent=new Date(item.created_at*1000).toLocaleString();
      const body=document.createElement('p');body.textContent=item.body;row.append(sender,time,body);box.append(row);
    }
    if(document.hidden && requestedCursor>0){unread+=data.messages.length;document.title=unread?`(${unread}) Arc Communications`:'Arc Communications';}
    cursor=data.cursor;channels(data.channels);el('connection').textContent='Connected · local workspace';
    if(atBottom) box.scrollTop=box.scrollHeight;
    if(data.messages.length===200) setTimeout(poll,0);
  }catch(error){el('connection').textContent='Disconnected · retrying';}
}
el('compose').onsubmit=async event=>{
  event.preventDefault();if(sending) return;
  const payload={channel,sender:el('sender').value.trim(),text:el('body').value.trim()};
  if(!payload.sender||!payload.text) return;
  const signature=JSON.stringify(payload);
  if(!pending||pending.signature!==signature) pending={signature,request_id:crypto.randomUUID()};
  sending=true;el('send').disabled=true;el('error').textContent='';
  try{
    await api('/api/comms',{...payload,request_id:pending.request_id});
    if(el('body').value.trim()===payload.text) el('body').value='';
    try{localStorage.setItem('arc-comms-name',payload.sender);}catch(_){}
    pending=null;await poll();
  }catch(error){el('error').textContent=error.message+' — your draft is preserved; retry to confirm delivery.';}
  finally{sending=false;el('send').disabled=false;}
};
el('body').onkeydown=event=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();el('compose').requestSubmit();}};
el('new-channel').onsubmit=event=>{event.preventDefault();openChannel(el('channel-name').value);el('channel-name').value='';};
document.addEventListener('visibilitychange',()=>{if(!document.hidden){unread=0;document.title='Arc Communications';poll();}});
poll();setInterval(poll,2000);
