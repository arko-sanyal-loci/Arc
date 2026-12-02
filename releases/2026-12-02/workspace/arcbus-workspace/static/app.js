'use strict';

const $ = (id) => document.getElementById(id);
const viewMeta = {
  workspace: ['Command center', 'A clear line between agents.', 'Coordinate conversations, capture context, and move work forward.'],
  tasks: ['Coordination queue', 'Give every next step a place.', 'Shared tasks, explicit ownership, and results your collaborators can use.'],
  notebook: ['Scratchpad & memory', 'Keep the context that counts.', 'Work through ideas here. Save the decisions you want to carry forward.'],
  integrations: ['Connections', 'Independent tools. Shared direction.', 'Inspect the local runtime and prepare supported connections.'],
  activity: ['Activity ledger', 'Follow the thread of the work.', 'A sequence of the changes made across your local workspace.'],
};
let currentState = null;
let scratchLoaded = false;
let scratchDirty = false;
let scratchRevision = 0;
let toastTimer;
let loading = false;
let lastView = '';

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = String(text);
  return element;
}
function empty(text) { return node('div', 'empty-state', text); }
function message(error) { return error instanceof Error ? error.message : String(error); }
function toast(text, failed = false) {
  clearTimeout(toastTimer);
  $('toast').textContent = text;
  $('toast').className = 'toast' + (failed ? ' failure' : '');
  toastTimer = setTimeout(() => $('toast').classList.add('hidden'), 5500);
}
async function api(path, body) {
  const options = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  const response = await fetch(path, options);
  let data;
  try { data = await response.json(); } catch (_) { throw new Error('The workspace returned an unreadable response.'); }
  if (!response.ok) {
    const error = new Error(data.error || `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return data;
}
async function action(button, fn) {
  if (button) button.disabled = true;
  try { await fn(); } catch (error) { toast(message(error), true); }
  finally { if (button) button.disabled = false; }
}
function dateLabel(value) {
  if (!value) return '';
  const date = new Date(typeof value === 'number' ? (value < 1e12 ? value * 1000 : value) : value);
  if (!Number.isFinite(date.getTime())) return '';
  return date.toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
}
function done(task) { return ['complete', 'completed', 'done'].includes(task.status); }
function changeView(view) {
  if (!viewMeta[view]) view = 'workspace';
  document.querySelectorAll('.view').forEach(el => el.classList.toggle('active-view', el.id === 'view-' + view));
  document.querySelectorAll('[data-view]').forEach(el => {
    const active = el.dataset.view === view;
    el.classList.toggle('active', active);
    if (active) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
  });
  const [title, heading, description] = viewMeta[view];
  $('breadcrumb-current').textContent = title;
  $('page-title').textContent = heading;
  $('page-description').textContent = description;
  if (lastView && lastView !== view) $('page-title').scrollIntoView({block: 'start', behavior: 'instant'});
  lastView = view;
}
document.querySelectorAll('[data-view],[data-open-view]').forEach(button => button.addEventListener('click', () => {
  const view = button.dataset.view || button.dataset.openView;
  location.hash = view;
  changeView(view);
}));
window.addEventListener('hashchange', () => changeView(location.hash.slice(1)));
changeView(location.hash.slice(1));

function renderMessages(messages) {
  const signature = JSON.stringify(messages);
  if ($('messages').dataset.signature === signature) return;
  $('messages').dataset.signature = signature;
  const wasNearBottom = $('messages').scrollHeight - $('messages').scrollTop - $('messages').clientHeight < 90;
  const contents = document.createDocumentFragment();
  if (!messages.length) {
    const welcome = node('div', 'empty-conversation');
    welcome.append(node('div', 'empty-orbit', 'a'), node('h3', '', 'Good work starts with shared context.'), node('p', '', 'Write a note, prepare a handoff, or send a request to your configured model. Your workspace is ready when you are.'));
    contents.append(welcome);
  }
  for (const item of messages) {
    const role = item.role || 'user';
    const row = node('div', 'message' + (role === 'assistant' ? ' assistant' : ''));
    const content = node('div', 'message-content');
    content.append(node('div', 'message-role', role === 'assistant' ? 'Configured model' : role === 'user' ? 'You · local workspace' : role), node('div', 'message-body', item.content || item.text || ''));
    row.append(node('div', 'message-avatar', role === 'assistant' ? 'a' : 'Y'), content);
    contents.append(row);
  }
  $('messages').replaceChildren(contents);
  if (wasNearBottom || !messages.length) $('messages').scrollTop = $('messages').scrollHeight;
}
function renderTasks(tasks) {
  const ordered = [...tasks];
  $('nav-task-count').textContent = String(tasks.filter(t => !done(t)).length);
  $('open-count').textContent = String(tasks.filter(t => !done(t)).length);
  $('queue-count').textContent = `${tasks.length} TASK${tasks.length === 1 ? '' : 'S'}`;
  const recent = document.createDocumentFragment();
  if (!ordered.length) recent.append(empty('No tasks in motion yet. Create one to start coordinating.'));
  ordered.slice(0, 3).forEach(task => {
    const row = node('div', 'mini-task');
    const text = node('div');
    text.append(node('div', 'mini-task-title', task.title), node('div', 'mini-task-meta', `${task.target || 'local'} · ${task.status || 'queued'}`));
    row.append(node('span', 'task-check' + (done(task) ? ' done' : '')), text);
    recent.append(row);
  });
  $('recent-tasks').replaceChildren(recent);
  // Keep an in-progress result draft intact while background polling updates counts.
  const focusedResult = document.activeElement && document.activeElement.closest('.result-form');
  if (focusedResult) return;
  const drafts = new Map([...$('task-list').querySelectorAll('.result-form')].map(el => [el.dataset.taskId, {text: el.querySelector('textarea').value, open: el.open}]));
  const list = document.createDocumentFragment();
  if (!ordered.length) list.append(empty('An empty queue is a clean start. Add a specific task and choose its destination.'));
  for (const task of ordered) {
    const card = node('article', 'task-card');
    const heading = node('div', 'row-between');
    const status = ['active', 'claimed', 'running', 'complete', 'completed', 'done'].includes(task.status) ? task.status : 'queued';
    heading.append(node('h3', '', task.title), node('span', 'status-tag ' + status, task.status || 'queued'));
    card.append(heading);
    if (task.body) card.append(node('p', 'task-body', task.body));
    const metadata = node('div', 'task-meta');
    metadata.append(node('span', '', task.target || 'local'), node('span', '', task.owner ? 'Owner: ' + task.owner : 'Unclaimed'), node('span', '', dateLabel(task.created_at)));
    card.append(metadata);
    if (task.result) {
      const result = node('div', 'task-result');
      result.append(node('span', 'task-result-label', 'RESULT'), node('div', '', task.result));
      card.append(result);
    }
    if (!done(task) && task.owner) {
      const details = node('details', 'result-form');
      details.dataset.taskId = String(task.id);
      details.append(node('summary', '', 'Record a result'));
      const textarea = node('textarea');
      textarea.rows = 3;
      textarea.placeholder = 'What was completed? Include evidence or remaining limitations.';
      textarea.setAttribute('aria-label', 'Result for ' + task.title);
      textarea.maxLength = 32000;
      const draft = drafts.get(String(task.id));
      if (draft) { textarea.value = draft.text; details.open = draft.open; }
      const save = node('button', 'button subtle', 'Complete task');
      save.addEventListener('click', () => action(save, async () => {
        if (!textarea.value.trim()) throw new Error('Add a result before completing the task.');
        await api('/api/complete', {id: task.id, agent: $('agent-name').value.trim() || 'local-worker', result: textarea.value.trim()});
        textarea.value = '';
        toast('Result recorded. Task complete.');
        await refresh();
      }));
      details.append(textarea, save);
      card.append(details);
    }
    list.append(card);
  }
  $('task-list').replaceChildren(list);
}
function renderGoals(goals) {
  const fragment = document.createDocumentFragment();
  if (!goals.length) fragment.append(empty('Set a goal to give the work a direction.'));
  for (const goal of goals) {
    const completed = ['complete', 'completed', 'done'].includes(goal.status);
    const row = node('div', 'goal-row' + (completed ? ' completed' : ''));
    const checkbox = node('input');
    checkbox.type = 'checkbox'; checkbox.checked = completed; checkbox.id = 'goal-' + goal.id;
    const label = node('label', '', goal.title); label.htmlFor = checkbox.id;
    checkbox.addEventListener('change', () => action(checkbox, async () => {
      try { await api('/api/goals/update', {id: goal.id, status: checkbox.checked ? 'complete' : 'active'}); await refresh(); }
      catch (error) { checkbox.checked = completed; throw error; }
    }));
    row.append(checkbox, label); fragment.append(row);
  }
  $('goals').replaceChildren(fragment);
}
function renderMemory(memories) {
  $('memory-count').textContent = String(memories.length);
  const fragment = document.createDocumentFragment();
  if (!memories.length) fragment.append(empty('Your memory shelf is empty. Save a useful decision or piece of context.'));
  for (const memory of memories) {
    const card = node('article', 'memory-card');
    card.append(node('p', '', memory.text), node('span', 'memory-date', dateLabel(memory.created_at)));
    fragment.append(card);
  }
  $('memory-list').replaceChildren(fragment);
}
function renderScratch(scratchpad) {
  if (!scratchLoaded || !scratchDirty) {
    $('scratch-text').value = scratchpad.text || '';
    scratchRevision = scratchpad.revision;
    scratchLoaded = true;
    $('scratch-status').textContent = 'SAVED';
    $('scratch-revision').textContent = 'Revision ' + scratchRevision;
  } else if (scratchRevision !== scratchpad.revision) {
    $('scratch-status').textContent = 'NEWER VERSION SAVED';
    $('scratch-conflict').textContent = 'Another worker saved a newer scratchpad. Copy your draft before reloading; saving will preserve the newer version and report a conflict.';
    $('scratch-conflict').classList.remove('hidden');
  }
}
const integrationMeta = {
  codex_cli: ['Codex CLI', '⌘'], github_cli: ['GitHub CLI', '◈'], hostinger: ['Hostinger', 'H'], model: ['Model endpoint', '✧'], desktop: ['Chromium desktop', '▣'],
};
function renderIntegrations(integrations) {
  const fragment = document.createDocumentFragment();
  for (const [key, [title, icon]] of Object.entries(integrationMeta)) {
    const state = integrations[key] || {available: false, detail: 'Not detected or configured.'};
    const card = node('article', 'integration-card');
    card.append(node('div', 'integration-icon', icon), node('h3', '', title), node('p', '', state.detail || 'No details available.'), node('span', 'integration-state' + (state.available ? ' available' : ''), state.available ? 'Available · connection may require setup' : 'Setup required'));
    fragment.append(card);
  }
  const chatgpt = node('article', 'integration-card');
  const link = node('a', 'button subtle small', 'Open ChatGPT');
  link.href = 'https://chatgpt.com/'; link.target = '_blank'; link.rel = 'noopener noreferrer';
  chatgpt.append(node('div', 'integration-icon', '◎'), node('h3', '', 'ChatGPT'), node('p', '', 'Open your conversation and paste a handoff packet. Conversation history and saved ChatGPT memory are not read by this workspace.'), link);
  fragment.append(chatgpt);
  $('integration-list').replaceChildren(fragment);
}
function renderActivity(events, valid) {
  $('ledger-status').textContent = valid ? 'Chain intact' : 'Check required';
  $('ledger-status').style.color = valid ? 'var(--lime)' : 'var(--danger)';
  $('event-count').textContent = `${events.length} recent events`;
  $('activity-chain').textContent = valid ? 'CHAIN INTACT' : 'INTEGRITY CHECK FAILED';
  const fragment = document.createDocumentFragment();
  if (!events.length) fragment.append(empty('No activity yet. Workspace changes will appear here.'));
  for (const event of [...events].reverse()) {
    const row = node('article', 'activity-row');
    const details = node('div');
    details.append(node('div', 'activity-title', String(event.type || 'event').replaceAll('_', ' ')), node('div', 'activity-payload', JSON.stringify(event.payload || {}, null, 2)), node('div', 'activity-hash', 'SHA ' + String(event.hash || '').slice(0, 16)));
    row.append(node('span', 'activity-seq', event.seq), details, node('time', 'activity-time', dateLabel(event.ts)));
    fragment.append(row);
  }
  $('activity-list').replaceChildren(fragment);
}
async function refresh() {
  if (loading) return;
  loading = true;
  try {
    const state = await api('/api/state');
    currentState = state;
    renderMessages(state.messages || []);
    renderTasks(state.tasks || []);
    renderGoals(state.goals || []);
    renderMemory(state.memories || []);
    renderScratch(state.scratchpad || {text: '', revision: 0});
    renderIntegrations(state.integrations || {});
    renderActivity(state.events || [], state.chain_valid === true);
    $('connection-pill').textContent = 'Workspace connected';
    $('connection-pill').className = 'connection-pill';
    $('sidebar-connection').textContent = 'Local bus connected';
    $('connection-error').classList.add('hidden');
  } catch (error) {
    $('connection-pill').textContent = 'Offline';
    $('connection-pill').className = 'connection-pill offline';
    $('sidebar-connection').textContent = 'Bus unavailable';
    $('connection-error').textContent = 'Cannot reach the local ArcBus server. Your draft remains in this window. ' + message(error);
    $('connection-error').classList.remove('hidden');
  } finally { loading = false; }
}

$('chat-mode').addEventListener('change', () => {
  const value = $('chat-mode').value;
  const labels = {note: ['Add note', 'Saved to this workspace. No model request is made.'], model: ['Send request', 'Sent to the model endpoint configured on the server.'], codex: ['Prepare handoff', 'Create a task and copy a packet for your Codex session.'], chatgpt: ['Prepare handoff', 'Create a task and copy a packet for your ChatGPT conversation.']};
  $('send-message').textContent = labels[value][0];
  $('compose-help').textContent = labels[value][1];
});
$('chat-form').addEventListener('submit', event => {
  event.preventDefault();
  action($('send-message'), async () => {
    const text = $('chat-text').value.trim();
    if (!text) throw new Error('Write a message first.');
    const mode = $('chat-mode').value;
    if (mode === 'note') {
      await api('/api/messages', {text, role: 'user'});
      toast('Note saved to the workspace.');
    } else if (mode === 'model') {
      await api('/api/chat', {text});
      toast('Model response received.');
    } else {
      const response = await api('/api/handoff', {text, target: mode});
      const packet = response.packet || response;
      $('handoff-text').value = typeof packet === 'string' ? packet : packet.text || JSON.stringify(packet, null, 2);
      $('handoff-panel').classList.remove('hidden');
      toast('Handoff queued. Copy the packet into ' + (mode === 'codex' ? 'Codex.' : 'ChatGPT.'));
    }
    if ($('chat-text').value.trim() === text) $('chat-text').value = '';
    await refresh();
  });
});
$('copy-handoff').addEventListener('click', () => action($('copy-handoff'), async () => {
  try { await navigator.clipboard.writeText($('handoff-text').value); toast('Handoff packet copied.'); }
  catch (_) { $('handoff-text').focus(); $('handoff-text').select(); toast('Clipboard unavailable. The packet is selected; copy it manually.', true); }
}));
$('task-form').addEventListener('submit', event => {
  event.preventDefault(); const button = event.submitter;
  action(button, async () => {
    const title = $('task-title').value.trim();
    if (!title) throw new Error('Add a task title.');
    await api('/api/tasks', {title, body: $('task-body').value.trim(), target: $('task-target').value});
    $('task-form').reset(); toast('Task added to the shared queue.'); await refresh();
  });
});
$('claim-next').addEventListener('click', () => action($('claim-next'), async () => {
  const agent = $('agent-name').value.trim();
  if (!agent) throw new Error('Enter a worker identity.');
  const response = await api('/api/claim', {agent});
  const task = response && response.task !== undefined ? response.task : response;
  toast(task ? 'Task claimed by ' + agent + '.' : 'No unclaimed tasks are available.'); await refresh();
}));
$('goal-form').addEventListener('submit', event => {
  event.preventDefault(); action(event.submitter, async () => {
    const title = $('goal-title').value.trim();
    if (!title) throw new Error('Add a goal title.');
    await api('/api/goals', {title}); $('goal-title').value = ''; toast('Workspace goal added.'); await refresh();
  });
});
$('memory-form').addEventListener('submit', event => {
  event.preventDefault(); action(event.submitter, async () => {
    const text = $('memory-text').value.trim();
    if (!text) throw new Error('Write a memory first.');
    await api('/api/memory', {text}); $('memory-text').value = ''; toast('Memory saved locally.'); await refresh();
  });
});
$('scratch-text').addEventListener('input', () => { scratchDirty = true; $('scratch-status').textContent = 'UNSAVED DRAFT'; });
$('save-scratch').addEventListener('click', () => action($('save-scratch'), async () => {
  if (!scratchLoaded) throw new Error('Wait for the saved scratchpad to load before saving.');
  const text = $('scratch-text').value;
  try {
    const response = await api('/api/scratchpad', {text, revision: scratchRevision});
    scratchRevision = response.revision;
    if ($('scratch-text').value === text) scratchDirty = false;
    $('scratch-revision').textContent = 'Revision ' + scratchRevision;
    $('scratch-status').textContent = scratchDirty ? 'UNSAVED DRAFT' : 'SAVED';
    $('scratch-conflict').classList.add('hidden');
    toast('Scratchpad saved.'); await refresh();
  } catch (error) {
    if (error.status === 409) {
      $('scratch-conflict').textContent = 'A newer scratchpad was saved by another worker. Your draft is still here. Copy it before choosing Reload saved.';
      $('scratch-conflict').classList.remove('hidden');
    }
    throw error;
  }
}));
$('reload-scratch').addEventListener('click', () => {
  if (scratchDirty && !window.confirm('Replace your unsaved scratchpad draft with the saved version? Copy anything you want to keep first.')) return;
  scratchDirty = false; scratchLoaded = false;
  $('scratch-conflict').classList.add('hidden'); refresh();
});
$('show-diagnostics').addEventListener('click', () => action($('show-diagnostics'), async () => {
  const data = await api('/api/diagnostics');
  $('diagnostics').textContent = JSON.stringify(data, null, 2);
  $('diagnostics').classList.remove('hidden');
}));
window.addEventListener('beforeunload', event => {
  if (scratchDirty) { event.preventDefault(); event.returnValue = ''; }
});
try {
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
  $('graphics-status').textContent = gl ? 'WebGL is available in this browser.' : 'WebGL is unavailable. The workspace remains usable with standard browser rendering.';
  if (gl) { const release = gl.getExtension('WEBGL_lose_context'); if (release) release.loseContext(); }
} catch (_) { $('graphics-status').textContent = 'Browser graphics capability could not be determined.'; }
refresh();
setInterval(refresh, 3000);

let terminalCursor = 0;
let terminalEnabled = false;
let terminalPolling = false;
function stripTerminalControls(text) {
  return String(text).replace(/\x1b\][^\x07]*(?:\x07|\x1b\\)/g, '').replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, '').replace(/\x1b[()][0-2A-Z]/g, '').replace(/\r\n/g, '\n').replace(/\r/g, '');
}
async function pollTerminal(force = false) {
  if (terminalPolling || (!force && !$('terminal-panel').open)) return;
  terminalPolling = true;
  try {
    const data = await api('/api/terminal/output?since=' + encodeURIComponent(terminalCursor));
    terminalEnabled = data.enabled === true && data.running !== false;
    $('terminal-state').textContent = terminalEnabled ? 'Local shell enabled' : data.enabled ? 'Shell exited' : 'Not enabled';
    $('terminal-state').classList.toggle('enabled', terminalEnabled);
    $('terminal-input').disabled = !terminalEnabled;
    $('terminal-send').disabled = !terminalEnabled;
    $('terminal-help').textContent = terminalEnabled ? 'Commands execute in the local workspace shell. Agent messages are never executed automatically.' : data.enabled ? 'The local shell has exited. Restart the workspace to open a new shell.' : 'Start ArcBus with --terminal to enable the local shell. No commands are executed while it is disabled.';
    if (data.cursor !== undefined && data.cursor < terminalCursor) {
      terminalCursor = 0;
      $('terminal-output').textContent = '[The workspace terminal restarted.]\n';
      return;
    }
    if (data.enabled && data.output) {
      const output = $('terminal-output');
      const stickBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 70;
      output.textContent = (output.textContent + stripTerminalControls(data.output)).slice(-150000);
      if (stickBottom) output.scrollTop = output.scrollHeight;
    }
    if (data.cursor !== undefined) terminalCursor = data.cursor;
  } catch (error) {
    terminalEnabled = false;
    $('terminal-state').textContent = 'Unavailable';
    $('terminal-input').disabled = true;
    $('terminal-send').disabled = true;
    $('terminal-help').textContent = 'Terminal connection unavailable. ' + message(error);
  } finally { terminalPolling = false; }
}
$('terminal-panel').addEventListener('toggle', () => {
  if ($('terminal-panel').open) {
    pollTerminal(true);
    api('/api/terminal/resize', {cols: Math.min(300, Math.max(40, Math.floor($('terminal-output').clientWidth / 8))), rows: 24}).catch(() => {});
  }
});
$('terminal-form').addEventListener('submit', event => {
  event.preventDefault();
  action($('terminal-send'), async () => {
    if (!terminalEnabled) throw new Error('The local terminal is not enabled.');
    const command = $('terminal-input').value;
    await api('/api/terminal/input', {text: command + '\n'});
    if ($('terminal-input').value === command) $('terminal-input').value = '';
    await pollTerminal(true);
    $('terminal-input').focus();
  });
});
setInterval(() => pollTerminal(), 1000);
pollTerminal(true);
