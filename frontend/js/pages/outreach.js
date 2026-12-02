import { api } from '../api.js';
import { initShell } from '../layout.js';
import { emptyState, esc, icons, setBusy, timeAgo, toast } from '../ui.js';

await initShell({ page: 'outreach', title: 'Generate Outreach' });
const content = document.getElementById('content');
const params = new URLSearchParams(location.search);
const TYPES = { cold_email: 'Cold email', follow_up: 'Follow-up email', linkedin: 'LinkedIn message', intro: 'Short introduction' };
const TONES = ['professional', 'friendly', 'direct', 'consultative'];
const safe = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : null);
const $ = (id) => document.getElementById(id);

const [{ items: customers }, company] = await Promise.all([api('/api/customers'), api('/api/company')]);

if (!customers.length) {
  content.innerHTML = `<div class="panel">${emptyState({ icon: 'users', title: 'No prospects yet', text: 'Add a customer first, then come back to draft outreach.', href: '/customers', cta: 'Add a customer' })}</div>`;
  icons();
} else {
  build();
}

function build() {
  content.innerHTML = `
    <div class="page-head"><div class="label">Outreach</div><h1 class="h-xl" style="margin-top:4px">Personalised outreach</h1>
      <p>Pick a prospect and a target. The system finds the strongest real signal about them, drafts a message around it and runs checks. You review, edit and approve. Nothing is ever sent.</p></div>
    <div class="outreach-grid">
      <section class="panel" style="padding:16px"><div class="form-grid one">
        <label class="field"><span class="label">Prospect</span><select id="customer">${customers.map((c) => `<option value="${esc(c.id)}" ${c.id === params.get('customer') ? 'selected' : ''}>${esc(c.company_name)} (${esc(c.customer_reference_id)})</option>`).join('')}</select></label>
        <label class="field"><span class="label">Research to base it on</span><select id="report"></select></label>
        <label class="field"><span class="label">Message type</span><select id="mtype">${Object.entries(TYPES).map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></label>
        <label class="field"><span class="label">Target role</span><input id="role" placeholder="e.g. Head of Data" maxlength="100"></label>
        <label class="field"><span class="label">Target name (optional)</span><input id="tname" maxlength="100"></label>
        <label class="field"><span class="label">Tone</span><select id="tone">${TONES.map((t) => `<option>${t}</option>`).join('')}</select></label>
        <label class="field"><span class="label">Call to action</span><input id="cta" maxlength="200" value="${esc(company.sales_strategy?.desired_call_to_action || '')}"></label>
        <label class="field"><span class="label">Extra instructions (optional)</span><textarea id="extra" rows="3" maxlength="1000" placeholder="e.g. Focus on data engineering hiring. Keep it under 80 words."></textarea></label>
        <button class="btn block" id="generate" type="button"><i data-lucide="sparkles"></i>Generate draft</button>
        <p class="mono-small">Extra instructions can change style and focus, never add facts. Without an AI model a labelled template draft is produced.</p></div></section>
      <section id="result"><div class="panel"><div class="empty"><div class="empty-title">No draft yet</div><p>Choose a prospect and press Generate.</p></div></div></section>
    </div>
    <div class="section-head" style="margin-top:32px"><div><div class="title">Drafts for this prospect</div></div></div>
    <div class="panel" id="history"></div>`;
  $('customer').addEventListener('change', loadForCustomer);
  $('generate').addEventListener('click', generate);
  loadForCustomer();
  icons();
}

async function loadForCustomer() {
  const cid = $('customer').value;
  try {
    const { items } = await api(`/api/customers/${cid}/research-history`);
    const done = items.filter((h) => h.status === 'completed');
    $('report').innerHTML = `<option value="">Latest available (prefers detailed)</option>${done.map((h) => `<option value="${esc(h.id)}">${esc(h.report_reference_id)} · ${esc(h.research_type)} · ${esc(new Date(h.created_at).toLocaleDateString())}</option>`).join('')}`;
    await loadHistory(cid);
  } catch (err) { toast(err.message, 'error'); }
}

async function loadHistory(cid) {
  const { items } = await api(`/api/customers/${cid}/outreach-history`);
  const box = $('history');
  if (!items.length) { box.innerHTML = emptyState({ icon: 'send', title: 'No drafts yet', text: 'Generated drafts appear here.' }); icons(); return; }
  box.innerHTML = `<table class="tbl"><thead><tr><th class="label">Type</th><th class="label">Hook</th><th class="label">Status</th><th class="label">Checks</th><th class="label">Created</th></tr></thead><tbody>
    ${items.map((h) => `<tr data-id="${esc(h.id)}"><td>${esc(TYPES[h.message_type] || h.message_type)}</td><td>${esc(h.hook_title || 'general introduction')}</td>
      <td><span class="badge ${h.status === 'approved' ? 'solid' : ''}">${esc(h.status)}</span></td><td class="mono-small">${esc((h.check_status || '').replace(/_/g, ' '))}</td>
      <td class="mono-small">${esc(timeAgo(h.created_at))}</td></tr>`).join('')}</tbody></table>`;
  box.querySelectorAll('tbody tr').forEach((tr) => tr.addEventListener('click', async () => {
    try { renderDraft(await api(`/api/outreach/${tr.dataset.id}`)); window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (err) { toast(err.message, 'error'); }
  }));
}

async function generate() {
  const btn = $('generate');
  setBusy(btn, true);
  try {
    const d = await api('/api/outreach/generate', { method: 'POST', body: {
      customer_id: $('customer').value, research_report_id: $('report').value || null, message_type: $('mtype').value,
      target_role: $('role').value.trim(), target_name: $('tname').value.trim(), tone: $('tone').value,
      call_to_action: $('cta').value.trim(), additional_prompt: $('extra').value.trim() } });
    renderDraft(d);
    await loadHistory($('customer').value);
    toast('Draft ready for review');
  } catch (err) {
    toast(err.message, 'error');
    if (err.code === 'company_not_configured') $('result').innerHTML = `<div class="panel">${emptyState({ icon: 'building-2', title: 'Company profile needed', text: err.message, href: '/company', cta: 'Open Company Information' })}</div>`;
    icons();
  } finally { setBusy(btn, false); }
}

function renderDraft(d) {
  const warnings = (d.warnings || []).map((w) => `<div class="notice soft"><span>${esc(w)}</span></div>`).join('');
  const h = d.hook;
  const s = h?.signal;
  const link = s && safe(s.source_url) && !s.simulated ? ` <a href="${esc(safe(s.source_url))}" target="_blank" rel="noopener noreferrer nofollow">source ↗</a>` : '';
  const hook = h
    ? `<div class="mini-card"><div class="label">Hook · ${esc((h.angle || '').replace(/_/g, ' '))}</div><h3>${esc(s.title)}</h3>
        <div class="mono-small">${esc(s.source_name || '')}${s.date ? ` · ${esc(s.date)}` : ''}</div><div>${esc(h.why_it_matters)}</div>
        <div class="mono-small">Product: ${esc(h.product_name || '—')}${h.feature ? ` · feature: ${esc(h.feature)}` : ''}</div>
        <div><span class="badge">${esc(s.confidence)} confidence</span> <span class="badge">${s.simulated ? 'simulated' : esc(s.basis)}</span> <span class="badge ${h.ai ? 'solid' : ''}">${h.ai ? 'AI-selected' : 'rule-based'}</span>${link}</div></div>`
    : `<div class="mini-card"><div class="label">Hook</div><div class="muted">No personalised hook was found. The draft is a general introduction.</div></div>`;
  const checks = d.checks.map((c) => `<li><span class="badge ${c.passed ? 'solid' : ''}">${c.passed ? 'pass' : esc(c.severity)}</span><span>${esc(c.detail)}</span></li>`).join('');
  $('result').innerHTML = `<div class="panel" style="padding:16px;display:flex;flex-direction:column;gap:16px">
    <div><span class="badge solid">${esc(d.status)}</span> <span class="badge">${esc(d.check_status.replace(/_/g, ' '))}</span>
      <span class="mono-small">${esc(TYPES[d.message_type] || '')} to ${esc(d.customer_name)}${d.target_role ? ` · ${esc(d.target_role)}` : ''} · ${d.generation.ai_draft ? `written by ${esc(d.generation.provider)}/${esc(d.generation.model)}` : 'template (no AI)'}</span></div>
    ${warnings}${hook}
    <div><div class="label" style="margin-bottom:6px">Checks</div><ul class="checks">${checks}</ul></div>
    <form id="draft-form" style="display:flex;flex-direction:column;gap:10px">
      ${d.message_type !== 'linkedin' ? `<label class="field"><span class="label">Subject</span><input id="subj" value="${esc(d.subject)}" maxlength="200"></label>` : ''}
      <label class="field"><span class="label">Message (edit freely)</span><textarea id="body" class="draft-body" rows="10" maxlength="5000">${esc(d.body)}</textarea></label>
      <div class="mono-small" id="wc"></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn ghost sm" id="save" type="submit">Save changes</button>
        <button class="btn sm" id="approve" type="button">Approve</button><button class="btn ghost sm" id="regen" type="button">Regenerate</button>
        <button class="btn ghost sm" id="copy" type="button">Copy</button></div>
      <p class="mono-small">Approving does not send anything. Copy the text into your own email or LinkedIn.</p></form></div>`;
  const body = $('body');
  const count = () => { $('wc').textContent = `${body.value.split(/\s+/).filter(Boolean).length} words (limit ${d.max_words})`; };
  body.addEventListener('input', count);
  count();
  const payload = () => ({ subject: $('subj')?.value || '', body: body.value });
  $('draft-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { renderDraft(await api(`/api/outreach/${d.id}`, { method: 'PUT', body: payload() })); toast('Saved. Checks re-run.'); } catch (err) { toast(err.message, 'error'); }
  });
  $('approve').addEventListener('click', async () => {
    try {
      await api(`/api/outreach/${d.id}`, { method: 'PUT', body: payload() });
      renderDraft(await api(`/api/outreach/${d.id}/approve`, { method: 'POST' }));
      toast('Approved. Nothing was sent.');
      loadHistory($('customer').value);
    } catch (err) { toast(err.message, 'error'); renderDraft(await api(`/api/outreach/${d.id}`)); }
  });
  $('regen').addEventListener('click', generate);
  $('copy').addEventListener('click', async () => {
    const text = (d.message_type !== 'linkedin' && $('subj').value ? `Subject: ${$('subj').value}\n\n` : '') + body.value;
    try { await navigator.clipboard.writeText(text); toast('Copied to clipboard'); } catch { toast('Copy failed: select the text and copy it manually', 'error'); }
  });
  icons();
}
