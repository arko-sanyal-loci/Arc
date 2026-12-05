'use strict';
(() => {
  let csrf = '', role = '', stopped = false, failures = 0, busy = false, timer, tokenTimer, pendingJob;
  const inflight = new Set();
  const $ = id => document.getElementById(id);
  const show = message => { $('notice').textContent = message; $('notice').hidden = false; };
  const make = (tag, value, className) => { const el = document.createElement(tag); el.textContent = value; if (className) el.className = className; return el; };
  async function api(path, data) {
    const options = { credentials: 'same-origin', cache: 'no-store', headers: {} };
    if (data !== undefined) { options.method = 'POST'; options.headers = { 'Content-Type': 'application/json', 'X-ArcNet-CSRF': csrf }; options.body = JSON.stringify(data); }
    const controller = new AbortController(); options.signal = controller.signal; inflight.add(controller);
    const deadline = setTimeout(() => controller.abort(), 15000);
    try {
    const response = await fetch('/arcnet' + path, options);
    if (response.status === 401 || response.status === 403) { stopped = true; clearTimeout(timer); show('Sign-in or permissions changed. Sign in again to continue.'); throw new Error('Authorization unavailable'); }
    if (!response.ok) throw new Error(response.status === 503 ? 'This operation needs additional setup or review.' : 'The request was not accepted. Check the current state before retrying.');
    return await response.json();
    } finally { clearTimeout(deadline); inflight.delete(controller); }
  }
  function action(label, fn) { const b = make('button', label, 'quiet'); b.type = 'button'; b.onclick = async () => { b.disabled = true; try { await fn(); await refresh(); } catch (e) { show(e.message); } finally { b.disabled = false; } }; return b; }
  function render(state) {
    $('node-count').textContent = state.nodes.length;
    $('pending-count').textContent = state.nodes.filter(n => n.status === 'pending').length;
    $('job-count').textContent = state.jobs.filter(j => ['queued', 'claimed'].includes(j.state)).length;
    $('vault-state').textContent = state.vault_state === 'sealed' ? 'Sealed' : 'Not configured';
    $('vault-detail').textContent = state.vault_state === 'sealed' ? 'A separate Arc vault key is loaded. No secret-reading route is exposed here.' : 'A separate Arc service vault key must be provisioned before secrets can be stored.';
    $('nodes').replaceChildren(); $('target').replaceChildren(make('option', 'Choose an approved system'));
    $('target').firstChild.value = '';
    state.nodes.forEach(node => {
      const row = document.createElement('tr'); row.append(make('td', node.label)); const status = document.createElement('td'); status.append(make('span', node.status, 'tag')); row.append(status);
      row.append(make('td', node.last_seen ? new Date(node.last_seen * 1000).toLocaleString() : 'Not received'));
      let health = 'Unknown'; try { health = JSON.parse(node.summary).reported?.health || 'Unknown'; } catch (_) { /* no inferred zero */ }
      row.append(make('td', health)); const buttons = document.createElement('td');
      if (role === 'administrator' && node.status === 'pending') buttons.append(action('Approve', () => api('/api/nodes/' + encodeURIComponent(node.id) + '/approve', {})));
      if (role === 'administrator' && ['pending', 'approved'].includes(node.status)) buttons.append(action('Revoke', () => api('/api/nodes/' + encodeURIComponent(node.id) + '/revoke', {})));
      row.append(buttons); $('nodes').append(row);
      if (node.status === 'approved') { const option = make('option', node.label); option.value = node.id; $('target').append(option); }
    });
    $('fleet-empty').hidden = state.nodes.length !== 0;
    $('jobs').replaceChildren();
    if (!state.jobs.length) $('jobs').append(make('p', 'No proposals yet.', 'muted'));
    state.jobs.forEach(job => { const el = make('div', '', 'job'); el.append(make('strong', job.operation.replaceAll('_', ' ')), make('small', job.id), make('p', job.state.replaceAll('_', ' ')));
      if (role === 'administrator' && job.state === 'pending_approval') el.append(action('Approve proposal', () => api('/api/jobs/' + encodeURIComponent(job.id) + '/approve', {})));
      $('jobs').append(el);
    });
  }
  function renderTopology(data) {
    const names = { devices: 'Devices', 'isolated-workspaces': 'Isolated workspaces', 'google-workspace': 'Google Workspace', 'servers-services': 'Servers & services', 'applications-github-redundancy': 'Apps, GitHub & redundancy' };
    $('topology-domains').replaceChildren();
    data.projection.domains.forEach(domain => {
      const button = make('button', '', 'quiet'); button.type = 'button'; button.append(make('span', names[domain.domain] || domain.domain), make('small', domain.nodes.length ? domain.nodes.length + ' recorded' : 'Awaiting inventory'));
      button.onclick = () => {
        $('topology-details').replaceChildren(make('strong', names[domain.domain] || domain.domain));
        if (!domain.nodes.length) $('topology-details').append(make('p', 'No verified inventory has been connected for this domain.', 'muted'));
        domain.nodes.forEach(record => { const line = make('p', record.node.ref + ' · ' + record.node.kind + ' · ' + record.state); $('topology-details').append(line);
          record.metrics.forEach(([metric, value]) => { $('topology-details').append(make('small', metric + ': ' + (value === null ? 'Unmeasured' : value))); $('topology-details').append(document.createElement('br')); });
          data.projection.issues.filter(issue => issue.node_ref === record.node.ref).forEach(issue => { const link = make('a', issue.repository + ' #' + issue.number + ' · referenced ' + issue.status); link.href = 'https://github.com/' + issue.repository + '/issues/' + issue.number; link.rel = 'noopener noreferrer'; $('topology-details').append(link); });
        });
      };
      $('topology-domains').append(button);
    });
  }
  async function refresh() {
    if (busy || stopped || document.hidden) return;
    busy = true;
    try { const [state, topology] = await Promise.all([api('/api/state'), api('/api/topology')]); render(state); renderTopology(topology); if (!state.policy_admission_configured) show('Dispatch is held until the required offline policy admission is configured.'); failures = 0; $('refresh-state').textContent = 'Last checked ' + new Date().toLocaleTimeString(); }
    catch (e) { failures++; show(e.message); $('refresh-state').textContent = 'Check unavailable · retrying with backoff'; }
    finally { busy = false; clearTimeout(timer); if (!stopped) timer = setTimeout(refresh, Math.min(300000, 15000 * 2 ** Math.min(failures, 5))); }
  }
  $('logout').onclick = async () => { try { await api('/auth/logout', {}); stopped = true; location.assign('/arcnet/'); } catch (e) { show(e.message); } };
  $('job-form').onsubmit = async e => { e.preventDefault(); const button = e.target.querySelector('button'); button.disabled = true; try { const body = { node_id: $('target').value, operation: $('operation').value, payload: {} }; const fingerprint = JSON.stringify(body); if (!pendingJob || pendingJob.fingerprint !== fingerprint) { if (!crypto.randomUUID) throw new Error('A current secure browser is required.'); pendingJob = { fingerprint, id: crypto.randomUUID() }; } await api('/api/jobs', { ...body, request_id: pendingJob.id }); pendingJob = undefined; await refresh(); } catch (err) { show(err.message); } finally { button.disabled = false; } };
  $('enroll').onclick = () => { if (!$('enrollment').showModal) { show('This browser does not support the secure enrollment dialog.'); return; } clearTimeout(tokenTimer); $('token-result').hidden = true; $('token').textContent = ''; $('enroll-form').hidden = false; $('enrollment').showModal(); };
  $('enrollment').addEventListener('close', () => { clearTimeout(tokenTimer); $('token').textContent = ''; $('node-label').value = ''; });
  $('enroll-form').onsubmit = async e => { e.preventDefault(); const button = e.target.querySelector('button'); button.disabled = true; try { const result = await api('/api/enrollments', { label: $('node-label').value, operations: ['probe', 'inventory'] }); $('enroll-form').hidden = true; $('token').textContent = result.enrollment_token; $('token-result').hidden = false; tokenTimer = setTimeout(() => { $('token').textContent = 'Invitation display expired.'; }, 600000); } catch (err) { show(err.message); } finally { button.disabled = false; } };
  document.addEventListener('visibilitychange', () => { clearTimeout(timer); if (!document.hidden && !stopped) refresh(); });
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); clearTimeout(tokenTimer); inflight.forEach(controller => controller.abort()); $('token').textContent = ''; });
  (async () => { try { const session = await api('/api/session'); csrf = session.csrf; role = session.role; $('who').textContent = session.principal + ' · ' + role.replaceAll('_', ' '); $('enroll').disabled = role !== 'administrator'; await refresh(); } catch (e) { show(e.message); } })();
})();
