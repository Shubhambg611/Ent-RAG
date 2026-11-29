// Atlas frontend: plain JS, talks to the FastAPI endpoints in app/main.py.
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c);
  return node;
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const isJson = (res.headers.get('content-type') || '').includes('application/json');
  const body = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    let msg = body && body.detail ? body.detail : `Request failed (${res.status})`;
    if (Array.isArray(msg)) msg = msg.map(d => d.msg).join('; ');
    throw new Error(msg);
  }
  return body;
}
const postJSON = (path, data) =>
  api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });

let toastTimer;
function toast(text) {
  const t = $('#toast');
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 3500);
}

const fmtDate = s => (s ? new Date(s).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '');
const fmtSize = n => (n == null ? '' : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);

/* ---------------- Tabs ---------------- */
const loaders = {};
function showTab(name) {
  $$('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  $$('main > .panel').forEach(p => (p.hidden = p.id !== `tab-${name}`));
  location.hash = name;
  loaders[name]?.();
}
$$('.tab').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));

/* ---------------- Chat ---------------- */
const CONV_KEY = 'atlas.conversation_id';
let conversationId = localStorage.getItem(CONV_KEY);

// Turn "[1]" in answer text into citation chips that show the source title on hover.
function renderAnswer(text, sources = []) {
  const frag = document.createDocumentFragment();
  const parts = text.split(/(\[\d+\])/g);
  for (const part of parts) {
    const m = part.match(/^\[(\d+)\]$/);
    if (m) {
      const src = sources.find(s => s.index === Number(m[1]));
      frag.append(el('span', { class: 'cite', title: src ? `${src.title}, page ${src.page}` : '' }, m[1]));
    } else if (part) {
      frag.append(part);
    }
  }
  return frag;
}

function addMessage(role, text, opts = {}) {
  $('#chat-empty')?.remove();
  const bubble = el('div', { class: 'bubble' });
  if (role === 'assistant' && !opts.plain) bubble.append(renderAnswer(text, opts.sources));
  else bubble.textContent = text;

  const msg = el('div', { class: `msg ${role} ${opts.variant || ''}` }, bubble);

  if (role === 'assistant' && opts.sources?.length) {
    const list = el('div', { class: 'sources', hidden: true },
      opts.sources.map(s => el('div', { class: 'source' },
        el('b', {}, `[${s.index}] ${s.title}`), ` · page ${s.page}`,
        el('p', {}, s.excerpt + (s.excerpt.length >= 320 ? '…' : '')))));
    const toggle = el('button', { class: 'btn ghost small', type: 'button' }, `${opts.sources.length} source${opts.sources.length > 1 ? 's' : ''}`);
    toggle.addEventListener('click', () => (list.hidden = !list.hidden));
    const foot = el('div', { class: 'msg-foot' }, toggle);
    if (opts.messageId) foot.append(...ratingButtons(opts.messageId));
    msg.append(foot, list);
  } else if (role === 'assistant' && opts.messageId) {
    msg.append(el('div', { class: 'msg-foot' }, ...ratingButtons(opts.messageId)));
  }

  $('#messages').append(msg);
  msg.scrollIntoView({ behavior: 'smooth', block: 'end' });
  return msg;
}

function ratingButtons(messageId) {
  const make = (rating, label, icon) => {
    const b = el('button', { class: 'rate', type: 'button', title: label, 'aria-label': label }, icon);
    b.addEventListener('click', async () => {
      try {
        await postJSON('/api/feedback', { message_id: messageId, rating });
        b.parentElement.querySelectorAll('.rate').forEach(x => x.classList.remove('on'));
        b.classList.add('on');
        toast('Thanks for the feedback');
      } catch (e) { toast(e.message); }
    });
    return b;
  };
  return [make(1, 'Helpful', '👍'), make(-1, 'Not helpful', '👎')];
}

function setConversation(id) {
  conversationId = id;
  if (id) localStorage.setItem(CONV_KEY, id); else localStorage.removeItem(CONV_KEY);
  $('#conv-label').textContent = id ? `Conversation ${id.slice(0, 8)}` : 'New conversation';
}

async function loadConversation() {
  if (!conversationId) return setConversation(null);
  try {
    const data = await api(`/api/conversations/${conversationId}/messages`);
    if (!data.messages.length) return setConversation(null);
    setConversation(conversationId);
    for (const m of data.messages) {
      addMessage(m.role, m.content, m.role === 'assistant' ? { sources: m.sources, messageId: m.id } : {});
    }
  } catch { setConversation(null); }
}

async function send(question) {
  addMessage('user', question);
  const pending = addMessage('assistant', 'Searching documents…', { plain: true, variant: 'pending' });
  $('#send').disabled = true;
  try {
    const r = await postJSON('/api/chat', { question, conversation_id: conversationId });
    pending.remove();
    setConversation(r.conversation_id);
    const variant = r.status === 'pending_approval' || r.status === 'no_evidence' ? 'warn' : '';
    addMessage('assistant', r.answer, { sources: r.sources, messageId: r.message_id, variant });
    if (r.status === 'pending_approval') refreshApprovalCount();
  } catch (e) {
    pending.remove();
    addMessage('assistant', e.message, { plain: true, variant: 'error' });
  } finally {
    $('#send').disabled = false;
    $('#question').focus();
  }
}

const q = $('#question');
q.addEventListener('input', () => { q.style.height = 'auto'; q.style.height = q.scrollHeight + 'px'; });
q.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#chat-form').requestSubmit(); }
});
$('#chat-form').addEventListener('submit', e => {
  e.preventDefault();
  const text = q.value.trim();
  if (text.length < 3) return toast('Please type at least 3 characters');
  q.value = ''; q.style.height = 'auto';
  send(text);
});
$$('.suggestion').forEach(b => b.addEventListener('click', () => send(b.textContent)));
$('#new-chat').addEventListener('click', () => {
  setConversation(null);
  $('#messages').replaceChildren(el('div', { class: 'empty' },
    el('h2', {}, 'New conversation'), el('p', { class: 'muted' }, 'Ask anything about your documents.')));
  q.focus();
});

/* ---------------- Documents ---------------- */
let docPoll;
async function loadDocuments() {
  clearTimeout(docPoll);
  try {
    const { documents } = await api('/api/documents');
    const rows = documents.map(d => el('tr', {},
      el('td', {}, d.title, d.error ? el('div', { class: 'err' }, d.error) : null),
      el('td', {}, el('span', { class: `badge ${d.status}` }, d.status)),
      el('td', { class: 'num' }, d.status === 'ready' ? String(d.chunk_count) : '–'),
      el('td', { class: 'num' }, fmtSize(d.size_bytes)),
      el('td', { class: 'muted small' }, (d.allowed_groups || []).join(', ')),
      el('td', { class: 'muted small' }, fmtDate(d.created_at)),
      el('td', {}, d.status === 'failed'
        ? el('button', { class: 'btn small', type: 'button', onclick: () => retry(d.id) }, 'Retry') : null)));
    $('#doc-rows').replaceChildren(...(rows.length ? rows
      : [el('tr', {}, el('td', { colspan: 7, class: 'muted' }, 'No documents yet. Upload one above.'))]));
    // Keep refreshing while anything is still being ingested.
    if (documents.some(d => d.status === 'pending' || d.status === 'processing')) {
      docPoll = setTimeout(loadDocuments, 2500);
    }
  } catch (e) {
    $('#doc-rows').replaceChildren(el('tr', {}, el('td', { colspan: 7, class: 'err' }, e.message)));
  }
}
loaders.documents = loadDocuments;

async function retry(id) {
  try { await api(`/api/documents/${id}/retry`, { method: 'POST' }); toast('Retrying ingestion'); loadDocuments(); }
  catch (e) { toast(e.message); }
}

const fileInput = $('#file');
const drop = $('#drop');
fileInput.addEventListener('change', () => {
  $('#file-label').textContent = fileInput.files[0]?.name || 'Choose a file or drop it here';
});
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => {
  if (e.dataTransfer.files.length) { fileInput.files = e.dataTransfer.files; fileInput.dispatchEvent(new Event('change')); }
});

$('#upload-form').addEventListener('submit', async e => {
  e.preventDefault();
  const file = fileInput.files[0];
  if (!file) return toast('Choose a file first');
  const form = new FormData();
  form.append('file', file);
  form.append('groups', $('#groups').value);
  const btn = $('#upload-btn');
  btn.disabled = true; btn.textContent = 'Uploading…';
  try {
    await api('/api/documents', { method: 'POST', body: form });
    toast(`${file.name} uploaded — indexing in the background`);
    e.target.reset();
    $('#groups').value = 'workspace';
    $('#file-label').textContent = 'Choose a file or drop it here';
    loadDocuments();
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; btn.textContent = 'Upload'; }
});
$('#refresh-docs').addEventListener('click', loadDocuments);

/* ---------------- Approvals ---------------- */
async function refreshApprovalCount() {
  try {
    const { approvals } = await api('/api/approvals');
    const n = approvals.filter(a => a.status === 'pending').length;
    const badge = $('#approval-count');
    badge.textContent = n; badge.hidden = n === 0;
    return approvals;
  } catch { return []; }
}

async function loadApprovals() {
  const list = $('#approval-list');
  try {
    const approvals = await refreshApprovalCount();
    if (!approvals.length) return list.replaceChildren(el('p', { class: 'muted' }, 'No approval requests.'));
    list.replaceChildren(...approvals.map(a => {
      const note = el('input', { placeholder: 'Reviewer note (optional)', maxlength: 500 });
      const decide = approve => async () => {
        try {
          await postJSON(`/api/approvals/${a.id}/decision`, { approve, note: note.value });
          toast(approve ? 'Approved' : 'Rejected'); loadApprovals();
        } catch (e) { toast(e.message); }
      };
      return el('div', { class: 'approval' },
        el('div', { class: 'row' },
          el('span', { class: `badge ${a.status}` }, a.status),
          el('span', { class: 'muted small' }, `${a.requester} · ${fmtDate(a.created_at)}`),
          a.reason ? el('span', { class: 'muted small' }, `· ${a.reason}`) : null),
        el('div', { class: 'q' }, a.question),
        a.status === 'pending'
          ? el('div', { class: 'row' }, note,
              el('button', { class: 'btn small ok', type: 'button', onclick: decide(true) }, 'Approve'),
              el('button', { class: 'btn small bad', type: 'button', onclick: decide(false) }, 'Reject'))
          : el('div', { class: 'muted small' },
              `Reviewed by ${a.reviewer} · ${fmtDate(a.reviewed_at)}${a.review_note ? ` — “${a.review_note}”` : ''}`));
    }));
  } catch (e) { list.replaceChildren(el('p', { class: 'err' }, e.message)); }
}
loaders.approvals = loadApprovals;
$('#refresh-approvals').addEventListener('click', loadApprovals);

/* ---------------- Admin ---------------- */
async function loadAdmin() {
  try {
    const [m, g] = await Promise.all([api('/api/admin/metrics'), api('/api/admin/guardrails')]);
    const count = (rows, key, val) => rows.filter(r => r[key] === val).reduce((s, r) => s + r.total, 0);
    const totalDocs = m.documents.reduce((s, r) => s + r.total, 0);
    const up = count(m.feedback, 'rating', 1), down = count(m.feedback, 'rating', -1);
    const stat = (label, value) => el('div', { class: 'stat' }, el('div', { class: 'label' }, label), el('div', { class: 'value' }, String(value)));
    $('#stats').replaceChildren(
      stat('Documents', totalDocs),
      stat('Ready', count(m.documents, 'status', 'ready')),
      stat('Failed', count(m.documents, 'status', 'failed')),
      stat('Helpful answers', up),
      stat('Unhelpful answers', down));
    const labels = { guardrail_input_blocked: 'Questions blocked (input)', guardrail_output_blocked: 'Answers redacted (output)' };
    $('#guardrail-list').replaceChildren(...(g.events.length
      ? g.events.map(e => el('div', { class: 'kv' }, el('span', {}, labels[e.action] || e.action), el('b', {}, String(e.total))))
      : [el('p', { class: 'muted' }, 'No guardrail events yet.')]));
  } catch (e) { $('#stats').replaceChildren(el('p', { class: 'err' }, e.message)); }
}
loaders.admin = loadAdmin;
$('#refresh-admin').addEventListener('click', loadAdmin);

/* ---------------- Start ---------------- */
loadConversation();
refreshApprovalCount();
showTab(['chat', 'documents', 'approvals', 'admin'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'chat');
