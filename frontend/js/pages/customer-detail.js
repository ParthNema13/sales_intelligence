import { api } from '../api.js';
import { initShell } from '../layout.js';
import { emptyState, esc, icons, setBusy, toast } from '../ui.js';

const customerId = location.pathname.split('/').filter(Boolean).pop();
const content = document.getElementById('content');

let customer = null;
try { customer = await api(`/api/customers/${encodeURIComponent(customerId)}`); } catch (err) { if (err.status !== 404) toast(err.message, 'error'); }
await initShell({ page: 'customers', title: 'Customer', crumbs: [{ label: 'Customers', href: '/customers' }, { label: customer?.company_name || 'Not found' }] });

if (!customer) {
  content.innerHTML = `<div class="panel">${emptyState({ icon: 'users', title: 'Customer not found', text: 'It may not exist in this workspace.', href: '/customers', cta: 'Back to customers' })}</div>`;
  icons();
  throw new Error('customer not found');
}

const STAGES = {
  queued: 'Queued', starting: 'Starting', deriving_requirements: 'Deriving customer requirements',
  ai_use_case_assessment: 'AI: assessing use-case relevance', matching_products: 'Matching products',
  recommending_subscription: 'Evaluating subscription plans', scoring: 'Calculating fit score',
  ai_narrative: 'AI: writing interpretation', writing_report: 'Writing report', completed: 'Completed',
  failed: 'Failed', interrupted: 'Interrupted',
};
const PARAM_GROUPS = [
  ['Company profile', ['industry_match', 'company_size_match', 'geographic_match', 'icp_fit']],
  ['Product compatibility', ['product_feature_compatibility', 'use_case_relevance']],
  ['Subscription compatibility', ['subscription_analysis']],
  ['Business opportunity', ['pain_points', 'opportunities', 'sales_approach', 'use_ai']],
];
const PARAM_LABELS = {
  industry_match: 'Industry compatibility', company_size_match: 'Company size / employee count', geographic_match: 'Geographic presence',
  icp_fit: 'Business model and maturity', product_feature_compatibility: 'Product feature compatibility', use_case_relevance: 'Use-case relevance',
  subscription_analysis: 'Subscription recommendation', pain_points: 'Potential pain points', opportunities: 'Business opportunities',
  sales_approach: 'Suggested sales approach', use_ai: 'AI interpretation (needs an LLM)',
};
const AGENT_LABELS = { company_intelligence: 'Company', growth_hiring: 'Hiring', news_developments: 'News', technology_operations: 'Technology', business_opportunity: 'Opportunity', report_generator: 'Report' };
const CONF = { high: 'High', medium: 'Medium', low: 'Low' };
const PROV = { fact: 'Fact', calculated: 'Calculated', inference: 'Inference', ai_interpretation: 'AI interpretation', recommendation: 'Recommendation' };

const state = { company: null, paramInfo: null, history: [], current: null, polling: null };
const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : '—');
const pct = (n) => `${Math.max(0, Math.min(100, n ?? 0))}%`;

// ---------- page skeleton ----------
const bi = customer.basic_information || {};
const kv = (label, value) => (value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length) ? '' :
  `<div class="label" style="display:flex;align-items:center">${esc(label)}</div><div>${esc(Array.isArray(value) ? value.join(', ') : value)}</div>`);
const enr = customer.enrichment_status || {};

content.innerHTML = `
  <div class="page-head">
    <div class="label">Customer · ${esc(customer.customer_reference_id)}</div>
    <h1 class="h-xl" style="margin-top:4px">${esc(customer.company_name)}</h1>
    <p>${esc(customer.domain || '')}
      ${customer.is_sample_data ? '<span class="badge solid" style="margin-left:8px">Sample data</span>' : ''}
      ${enr.provider ? `<span class="badge" style="margin-left:6px">Enrichment: ${esc(enr.provider)}</span>` : ''}</p>
  </div>
  <div class="section-head"><div class="title">Company profile</div></div>
  <div class="panel kv" style="margin-bottom:32px">
    ${kv('Industry', bi.industry)}${kv('Employees', bi.employee_count != null ? Number(bi.employee_count).toLocaleString() : null)}
    ${kv('Business model', bi.business_model)}${kv('Maturity', bi.business_maturity)}${kv('Headquarters', bi.headquarters || bi.headquarters_country)}
    ${kv('Presence', bi.geographic_presence)}${kv('Known technologies', bi.known_technologies)}${kv('Description', bi.description)}
    ${Object.keys(bi).length ? '' : '<div class="label">Profile</div><div class="muted">No company information available yet.</div>'}
  </div>
  <div id="editor"></div>
  <div class="section-head"><div><div class="title">General research</div><div class="sub">General: fast, from the profile above. Detailed: six specialised agents research the company, hiring, news and technology</div></div></div>
  <div class="panel" id="research">
    <div id="readiness"></div>
    <div id="tools-note"></div>
    <div class="toolbar">
      <button class="btn" id="run" type="button"><i data-lucide="search"></i>Run General Research</button>
      <button class="btn" id="run-detailed" type="button"><i data-lucide="layers"></i>Run Detailed Research</button>
      <button class="btn ghost" id="toggle-params" type="button"><i data-lucide="settings"></i>Parameters</button>
      <span class="mono-small" id="ai-note"></span>
    </div>
    <div class="params" id="params"></div>
    <div id="status"></div>
    <div id="report"></div>
  </div>
  <div class="section-head" style="margin-top:32px"><div><div class="title">Previous reports</div><div class="sub">Reports are never overwritten; refreshing creates a new one</div></div></div>
  <div class="panel" id="history"></div>`;
icons();

const $ = (id) => document.getElementById(id);

// ---------- setup ----------
async function init() {
  renderEditor();
  try {
    [state.company, state.paramInfo] = await Promise.all([api('/api/company'), api('/api/research/parameters')]);
  } catch (err) { toast(err.message, 'error'); return; }

  if (!state.company.ready_for_research) {
    $('readiness').innerHTML = `<div class="toolbar"><div class="notice">
      <b>Complete your company configuration first.</b>
      <span>General Research compares this customer with your products and subscription plans. ${esc(state.company.configuration_gaps.join(' '))}</span>
      <a class="btn sm" href="/company">Go to Company Information <i data-lucide="arrow-right"></i></a></div></div>`;
    $('run').disabled = true;
    $('run-detailed').disabled = true;
  }
  renderToolsNote();
  $('ai-note').textContent = state.paramInfo.ai_available ? 'AI interpretation available' : 'No LLM configured: rule-based research only';
  renderParams();
  $('toggle-params').addEventListener('click', () => $('params').classList.toggle('open'));
  $('run').addEventListener('click', () => startRun('general'));
  $('run-detailed').addEventListener('click', () => startRun('detailed'));
  icons();

  await loadHistory();
  const want = new URLSearchParams(location.search).get('report');
  const latest = state.history.find((h) => h.status === 'completed');
  const active = state.history.find((h) => h.status === 'pending' || h.status === 'processing');
  if (active) watch(active.id);
  else if (want) openReport(want);
  else if (latest) openReport(latest.id);
  else $('report').innerHTML = `<div class="empty"><div class="empty-title">No research yet</div><p>Run General Research to analyse this customer.</p></div>`;
}

function renderToolsNote() {
  const t = state.paramInfo.tools;
  const notes = (t.notes || []).map(esc).join(' ');
  if (t.mode === 'simulated') {
    $('tools-note').innerHTML = `<div class="toolbar"><div class="notice"><b>SIMULATED research mode.</b><span>${notes} Detailed research results are fictional development data, never real research about the customer.</span></div></div>`;
  } else if (t.mode === 'limited' || t.mode === 'none') {
    $('tools-note').innerHTML = `<div class="toolbar"><div class="notice soft"><b>Limited detailed research.</b><span>${notes}</span></div></div>`;
  }
  if (t.mode === 'none') $('run-detailed').disabled = true;
}

function renderParams() {
  const { defaults, weights, ai_available } = state.paramInfo;
  $('params').innerHTML = `<div class="params-grid">${PARAM_GROUPS.map(([title, keys]) => `
    <fieldset><legend class="label">${title}</legend>
      ${keys.map((k) => `<label class="chk"><input type="checkbox" name="${k}" ${defaults[k] && !(k === 'use_ai' && !ai_available) ? 'checked' : ''} ${k === 'use_ai' && !ai_available ? 'disabled' : ''}>
        <span>${PARAM_LABELS[k]}${weights[k] !== undefined ? ` <span class="mono-small">(weight ${weights[k]})</span>` : ''}</span></label>`).join('')}
    </fieldset>`).join('')}</div>
    <p class="mono-small" style="margin-top:14px">Weights come from the backend (FIT_SCORE_WEIGHTS) and are re-normalised over the enabled criteria that have data. At least one fit criterion must stay enabled.</p>`;
}
function collectParams() {
  const out = {};
  document.querySelectorAll('#params input[type=checkbox]').forEach((c) => { out[c.name] = c.checked; });
  return out;
}

// ---------- run / poll ----------
async function startRun(kind) {
  const buttons = [$('run'), $('run-detailed')];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const url = `/api/customers/${customerId}/${kind === 'detailed' ? 'detailed-research' : 'general-research'}`;
    const body = kind === 'detailed' ? { use_ai: !$('params').querySelector('input[name=use_ai]')?.disabled && ($('params').querySelector('input[name=use_ai]')?.checked ?? true) } : { parameters: collectParams() };
    const st = await api(url, { method: 'POST', body });
    watch(st.report_id);
  } catch (err) {
    toast(err.message, 'error');
    if (err.code === 'company_not_configured') $('readiness').innerHTML = `<div class="toolbar"><div class="notice"><b>${esc(err.message)}</b><a class="btn sm" href="/company">Go to Company Information <i data-lucide="arrow-right"></i></a></div></div>`;
    enableButtons();
    icons();
  }
}

function enableButtons() {
  const ready = state.company?.ready_for_research;
  $('run').disabled = !ready;
  $('run-detailed').disabled = !ready || state.paramInfo?.tools?.mode === 'none';
}

function showStatus(st) {
  const failed = st.status === 'failed';
  const detailed = st.research_type === 'detailed';
  const agents = (st.agents || []).map((a) => `<span class="badge ${a.status === 'completed' ? 'solid' : ''}" title="${esc(a.status)}">${esc(AGENT_LABELS[a.agent] || a.agent)}: ${esc(a.status)}</span>`).join(' ');
  $('status').innerHTML = `<div class="status-line" style="flex-wrap:wrap">${failed ? '' : '<div class="spinner"></div>'}
    <span class="badge ${failed ? 'solid' : ''}">${esc(st.status)}</span>
    <span>${esc(STAGES[st.current_stage] || st.current_stage || '')}</span>
    ${detailed && !failed ? `<div class="bar" style="width:220px"><i style="width:${pct(st.progress)}"></i></div><span class="mono-small">${esc(st.progress ?? 0)}%</span>` : ''}
    ${failed ? `<span class="muted">${esc(st.error || '')}</span>` : ''}</div>
    ${agents ? `<div class="status-line" style="flex-wrap:wrap"><span class="label">Agents</span>${agents}</div>` : ''}`;
}

function watch(reportId) {
  clearInterval(state.polling);
  $('run').disabled = true;
  $('run-detailed').disabled = true;
  const tick = async () => {
    try {
      const st = await api(`/api/research/${reportId}/status`);
      showStatus(st);
      if (st.status === 'completed' || st.status === 'failed') {
        clearInterval(state.polling);
        enableButtons();
        await loadHistory();
        if (st.status === 'completed') { $('status').innerHTML = ''; await openReport(reportId); } else toast(st.error || 'Research failed', 'error');
      }
    } catch (err) { clearInterval(state.polling); toast(err.message, 'error'); enableButtons(); }
  };
  tick();
  state.polling = setInterval(tick, 1500);
}

// ---------- history ----------
async function loadHistory() {
  try { state.history = (await api(`/api/customers/${customerId}/research-history`)).items; } catch (err) { toast(err.message, 'error'); }
  const box = $('history');
  if (!state.history.length) { box.innerHTML = emptyState({ icon: 'file-search', title: 'No research reports available', text: 'Reports appear here once research has run.' }); icons(); return; }
  box.innerHTML = `<table class="tbl"><thead><tr><th class="label">Report</th><th class="label">Type</th><th class="label">Status</th><th class="label">Fit</th><th class="label">Plan</th><th class="label">Created</th></tr></thead><tbody>
    ${state.history.map((h) => `<tr class="hist-row ${state.current === h.id ? 'current' : ''}" data-id="${esc(h.id)}">
      <td><span class="badge">${esc(h.report_reference_id)}</span> ${h.refreshed_from ? '<span class="mono-small">refresh</span>' : ''}</td>
      <td><span class="badge">${esc(h.research_type)}</span>${h.simulated ? ' <span class="badge solid">simulated</span>' : ''}</td>
      <td><span class="badge ${h.status === 'completed' ? 'solid' : ''}">${esc(h.status)}</span></td>
      <td>${h.fit_overall != null ? `${h.fit_overall.toFixed(1)} <span class="mono-small">${esc(h.fit_band)}</span>` : '—'}</td>
      <td>${esc(h.recommended_plan || '—')}${h.plan_provisional ? ' <span class="mono-small">(provisional)</span>' : ''}</td>
      <td class="mono-small">${esc(fmt(h.created_at))}</td></tr>`).join('')}</tbody></table>`;
  box.querySelectorAll('tbody tr').forEach((tr) => tr.addEventListener('click', () => {
    const h = state.history.find((x) => x.id === tr.dataset.id);
    if (h.status === 'completed') openReport(h.id); else watch(h.id);
  }));
}

// ---------- report ----------
async function openReport(id) {
  try {
    const r = await api(`/api/research/${id}`);
    state.current = r.id;
    if (r.research_status !== 'completed') { showStatus({ status: r.research_status, current_stage: r.current_stage, error: r.error, research_type: r.research_type, progress: r.progress, agents: r.agent_executions }); return; }
    $('report').innerHTML = r.research_type === 'detailed' ? renderDetailedReport(r) : renderReport(r);
    $('refresh')?.addEventListener('click', async () => {
      try { const st = await api(`/api/research/${r.id}/refresh`, { method: 'POST' }); watch(st.report_id); } catch (err) { toast(err.message, 'error'); }
    });
    document.querySelectorAll('.hist-row').forEach((tr) => tr.classList.toggle('current', tr.dataset.id === r.id));
    icons();
  } catch (err) { toast(err.message, 'error'); }
}

function dimRow(d) {
  if (d.status === 'evaluated') {
    return `<div class="dim"><span class="dim-name">${esc(d.label)}</span><div class="bar"><i style="width:${pct(d.score)}"></i></div>
      <span><b>${d.score.toFixed(0)}</b> <span class="mono-small">${(d.effective_weight * 100).toFixed(0)}%</span></span><div class="dim-expl">${esc(d.explanation)}</div></div>`;
  }
  return `<div class="dim"><span class="dim-name">${esc(d.label)}</span><div class="bar off"><i style="width:0"></i></div>
    <span class="mono-small">${d.status === 'disabled' ? 'off' : 'n/a'}</span><div class="dim-expl">${esc(d.explanation)}</div></div>`;
}

function productCard(m, recommended) {
  const li = (arr) => (arr.length ? `<ul>${arr.map((x) => `<li>${x}</li>`).join('')}</ul>` : '');
  return `<div class="mini-card">
    <div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start"><h3>${esc(m.product_name)}</h3>
      <span>${recommended.includes(m.product_name) ? '<span class="badge solid">Recommended</span>' : ''}</span></div>
    ${m.relevance_score != null ? `<div><div class="bar"><i style="width:${pct(m.relevance_score)}"></i></div><div class="mono-small" style="margin-top:4px">Relevance ${m.relevance_score.toFixed(0)}/100 · use-case ${esc(m.use_case_rating)} (${esc(m.rating_method)})</div></div>` : '<div class="mono-small">Not scored: not enough information.</div>'}
    ${m.matching_features.length ? `<div class="label">Matching features</div>${li(m.matching_features.map((f) => `${esc(f.feature)} <span class="mono-small">for ${esc(f.requirement)} (${esc(f.basis)})</span>`))}` : ''}
    ${m.potential_use_cases.length ? `<div class="label">Potential use cases</div>${li(m.potential_use_cases.map(esc))}` : ''}
    ${m.unmet_requirements.length ? `<div class="label">Unmet requirements</div>${li(m.unmet_requirements.map((u) => `${esc(u.requirement)} <span class="mono-small">(${esc(u.basis)})</span>`))}` : ''}
    <div class="mono-small">${esc(m.explanation)}</div></div>`;
}

function subscriptionCard(s) {
  if (!s) return '<div class="mini-card"><div class="muted">Subscription analysis was disabled for this run.</div></div>';
  const li = (arr) => (arr.length ? `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
  const rows = s.plan_evaluations.map((e) => `<tr class="${e.plan_name === s.plan_name ? 'pick' : ''}"><td>${esc(e.plan_name)}</td><td>${esc(e.price_display || '—')}</td>
    <td>${e.in_intended_range === null ? '—' : e.in_intended_range ? 'yes' : 'no'}</td><td>${e.hard_violations.length ? esc(e.hard_violations.join(' ')) : '<span class="muted">none</span>'}</td></tr>`).join('');
  return `<div class="mini-card">
    <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center">
      <h3>${s.plan_name ? esc(s.plan_name) : 'No plan recommended'} ${s.price_display ? `<span class="mono-small">${esc(s.price_display)}</span>` : ''}</h3>
      <span>${s.provisional ? '<span class="badge">Provisional</span>' : '<span class="badge solid">Confirmed by data</span>'}
        ${s.status === 'no_suitable_plan' ? '<span class="badge">Closest fit only</span>' : ''}</span></div>
    ${s.provisional_reasons.length ? `<div class="label">Why provisional</div>${li(s.provisional_reasons)}` : ''}
    ${s.why_suitable.length ? `<div class="label">Why it is suitable</div>${li(s.why_suitable)}` : ''}
    ${s.requirements_satisfied.length ? `<div class="label">Requirements satisfied</div>${li(s.requirements_satisfied)}` : ''}
    ${s.limitations.length ? `<div class="label">Limitations</div>${li(s.limitations)}` : ''}
    ${s.why_not_lower ? `<div class="label">Why not a lower plan</div><div class="mono-small">${esc(s.why_not_lower)}</div>` : ''}
    ${s.why_not_higher ? `<div class="label">Why not a higher plan</div><div class="mono-small">${esc(s.why_not_higher)}</div>` : ''}
    <div style="overflow-x:auto"><table class="plan-table"><thead><tr><th class="label">Plan</th><th class="label">Price</th><th class="label">In range</th><th class="label">Blocking issues</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
}

function renderReport(r) {
  const fit = r.fit_score;
  const off = Object.entries(r.parameters).filter(([, v]) => v === false).map(([k]) => PARAM_LABELS[k] || k);
  const llm = r.llm || {};
  const llmNote = (llm.messages || []).map((m) => `<div class="notice soft"><span><b>AI:</b> ${esc(m)}</span></div>`).join('');
  return `<div class="report-body">
    <div class="report-meta">
      <div><span class="badge">${esc(r.report_reference_id)}</span> <span class="mono-small">Created ${esc(fmt(r.created_at))} · completed ${esc(fmt(r.completed_at))}
        ${llm.provider ? ` · AI: ${esc(llm.provider)}/${esc(llm.model)}` : ''}</span></div>
      <button class="btn ghost sm" id="refresh" type="button"><i data-lucide="arrow-right"></i>Refresh research</button>
    </div>
    ${off.length ? `<div class="mono-small">Disabled for this run: ${esc(off.join(', '))}</div>` : ''}
    ${llmNote}
    <div class="legend">${Object.entries(PROV).map(([k, v]) => `<span class="badge p-${k}">${v}</span>`).join('')}
      <span class="mono-small" style="align-self:center">Every statement in the report is labelled with how it was produced.</span></div>

    <section><div class="section-head"><div class="title">Customer fit score</div></div>
      <div class="fit"><div class="fit-score"><div class="label">Overall</div>
        <div class="fit-num">${fit.overall != null ? fit.overall.toFixed(1) : '—'}<small> /100</small></div>
        <div><span class="badge solid">${esc(fit.band)}</span> <span class="badge">${esc(fit.confidence)} confidence</span></div>
        <div class="mono-small">${(fit.coverage * 100).toFixed(0)}% of enabled weighting evaluated${fit.provisional ? ' · provisional' : ''}</div></div>
        <div>${fit.dimensions.map(dimRow).join('')}<p class="mono-small" style="margin-top:10px">${esc(fit.explanation)}</p>
        ${fit.formula ? `<p class="mono-small" style="margin-top:6px">= ${esc(fit.formula)}</p>` : ''}</div></div></section>

    <section><div class="section-head"><div class="title">Products</div></div>
      <div class="cards-2">${r.product_matches.map((m) => productCard(m, r.recommended_products)).join('')}</div></section>

    <section><div class="section-head"><div class="title">Recommended subscription</div></div>${subscriptionCard(r.subscription_recommendation)}</section>

    <section><div class="section-head"><div class="title">Full report</div></div>
      ${r.final_report.sections.map((s, i) => `<details class="sec" ${i === 0 ? 'open' : ''}><summary><span>${i + 1}. ${esc(s.title)}</span><span class="mono-small">${s.items.length}</span></summary>
        <ul>${s.items.map((it) => `<li><span class="badge p-${esc(it.provenance)}">${esc(PROV[it.provenance] || it.provenance)}</span>
          <span>${esc(it.text)}${it.source ? ` <span class="mono-small">— ${esc(it.source)}</span>` : ''}</span></li>`).join('') || '<li class="muted">Nothing to report.</li>'}</ul></details>`).join('')}</section>
  </div>`;
}


// ---------- detailed report ----------
const safeUrl = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : null);
const confBadge = (c) => `<span class="badge ${c === 'high' ? 'solid' : ''}">${esc(CONF[c] || c)} confidence</span>`;
const refLinks = (refs) => (refs || []).map((n) => `<a class="ref" href="#src-${n}">[${n}]</a>`).join('');

function agentTable(execs) {
  return `<div style="overflow-x:auto"><table class="plan-table"><thead><tr><th class="label">Agent</th><th class="label">Status</th><th class="label">Time</th><th class="label">Tools used</th><th class="label">Evidence</th><th class="label">Findings</th><th class="label">AI</th></tr></thead><tbody>
    ${execs.map((e) => `<tr><td><b>${esc(AGENT_LABELS[e.agent] || e.agent)}</b><div class="mono-small">${esc(e.role)}</div></td>
      <td><span class="badge ${e.status === 'completed' ? 'solid' : ''}">${esc(e.status)}</span>${e.error ? `<div class="mono-small">${esc(e.error)}</div>` : ''}</td>
      <td>${e.duration_ms != null ? (e.duration_ms / 1000).toFixed(1) + 's' : '—'}</td>
      <td>${(e.tools_used || []).filter((t) => !t.optional || t.ok).map((t) => `<div class="mono-small">${t.ok ? '✓' : '✗'} ${esc(t.tool)}: ${esc(t.input.slice(0, 60))}${t.ok ? ` (${t.results})` : ` - ${esc(t.error || 'failed')}`}</div>`).join('') || '<span class="muted">none</span>'}</td>
      <td>${esc(e.evidence_count)}</td><td>${esc(e.findings_count)}</td><td>${e.llm_used ? 'yes' : 'no'}</td></tr>
      ${(e.limitations || []).length ? `<tr><td></td><td colspan="6" class="mono-small">${e.limitations.map((l) => `• ${esc(l)}`).join('<br>')}</td></tr>` : ''}`).join('')}</tbody></table></div>`;
}

function findingsExplorer(r) {
  const groups = {};
  r.findings.forEach((f) => { (groups[f.agent] = groups[f.agent] || []).push(f); });
  const order = Object.keys(AGENT_LABELS).filter((a) => groups[a]);
  if (!order.length) return '<div class="muted">No findings were produced.</div>';
  return order.map((agent) => `<details class="sec"><summary><span>${esc(AGENT_LABELS[agent])} agent</span><span class="mono-small">${groups[agent].length} finding(s)</span></summary>
    <ul>${groups[agent].map((f) => { const url = f.simulated ? null : safeUrl(f.source_url); return `<li style="flex-direction:column;gap:4px">
      <div><b>${esc(f.title)}</b> <span class="badge">${esc(f.category.replace(/_/g, ' '))}</span> ${confBadge(f.confidence)} <span class="badge p-${f.basis === 'reported' ? 'fact' : f.basis === 'ai' ? 'ai_interpretation' : 'inference'}">${f.basis === 'reported' ? 'reported by source' : f.basis === 'ai' ? 'AI interpretation' : 'rule-based inference'}</span>${f.simulated ? ' <span class="badge solid">simulated</span>' : ''}</div>
      <div>${esc(f.description)}</div>
      ${f.relevance_to_product ? `<div class="mono-small">Relevance: ${esc(f.relevance_to_product)}</div>` : ''}
      ${f.evidence.map((q) => `<div class="mono-small" style="border-left:2px solid var(--line);padding-left:8px">“${esc(q)}”</div>`).join('')}
      <div class="mono-small">Source: ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer nofollow">${esc(f.source_name)}</a>` : esc(f.source_name) + (f.simulated ? ' (simulated, no real link)' : '')}
        · published ${esc(f.publication_date || 'date not stated')} · accessed ${esc((f.date_accessed || '').slice(0, 10))}</div></li>`; }).join('')}</ul></details>`).join('');
}

function sourcesList(r) {
  if (!r.sources.length) return '<div class="muted">No sources were retrieved.</div>';
  return `<ol style="list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px">${r.sources.map((s) => { const url = safeUrl(s.url); return `<li id="src-${s.n}" style="display:flex;gap:10px">
    <span class="badge">${s.n}</span><div><div>${url && !s.simulated ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer nofollow"><b>${esc(s.title)}</b></a>` : `<b>${esc(s.title)}</b>`}</div>
    <div class="mono-small">${esc(s.source_name)} · ${esc(s.kind.replace(/_/g, ' '))} · published ${esc(s.published_date || 'date not stated')} · accessed ${esc(s.accessed_at.slice(0, 10))} · ${confBadge(s.confidence)}${s.first_party ? ' · company website' : ''}${s.simulated ? ' · <b>SIMULATED</b>' : ''}</div></div></li>`; }).join('')}</ol>`;
}

function renderDetailedReport(r) {
  const fit = r.fit_score;
  const llm = r.llm || {};
  const banner = r.simulated
    ? `<div class="notice"><b>SIMULATED DATA.</b><span>Part or all of this report comes from the fictional development adapter. None of it is real research about this customer.</span></div>`
    : (r.tools?.mode !== 'live' ? `<div class="notice soft"><b>Limited research.</b><span>${(r.tools?.notes || []).map(esc).join(' ')}</span></div>` : '');
  const llmNote = (llm.messages || []).map((m) => `<div class="notice soft"><span><b>AI:</b> ${esc(m)}</span></div>`).join('');
  const counts = { high: 0, medium: 0, low: 0 };
  r.findings.forEach((f) => { counts[f.confidence] += 1; });
  return `<div class="report-body">
    <div class="report-meta">
      <div><span class="badge">${esc(r.report_reference_id)}</span> <span class="badge solid">detailed</span>
        <span class="mono-small">Created ${esc(fmt(r.created_at))} · completed ${esc(fmt(r.completed_at))}${llm.provider ? ` · AI: ${esc(llm.provider)}/${esc(llm.model)}` : ''}</span></div>
      <button class="btn ghost sm" id="refresh" type="button"><i data-lucide="arrow-right"></i>Refresh research</button>
    </div>
    ${banner}${llmNote}
    <div class="legend">${Object.entries(PROV).map(([k, v]) => `<span class="badge p-${k}">${v}</span>`).join('')}
      <span class="mono-small" style="align-self:center">Numbers like [3] point to the source list. Confidence: ${counts.high} high · ${counts.medium} medium · ${counts.low} low.</span></div>

    <section><div class="section-head"><div class="title">Agents</div></div>${agentTable(r.agent_executions)}</section>

    <section><div class="section-head"><div class="title">Customer fit score</div></div>
      <div class="fit"><div class="fit-score"><div class="label">Overall</div>
        <div class="fit-num">${fit.overall != null ? fit.overall.toFixed(1) : '—'}<small> /100</small></div>
        <div><span class="badge solid">${esc(fit.band)}</span> <span class="badge">${esc(fit.confidence)} profile coverage</span></div></div>
        <div>${fit.dimensions.map(dimRow).join('')}<p class="mono-small" style="margin-top:10px">${esc(fit.explanation)}</p></div></div></section>

    <section><div class="section-head"><div class="title">Products</div></div>
      <div class="cards-2">${r.product_matches.map((m) => productCard(m, r.recommended_products)).join('')}</div></section>
    <section><div class="section-head"><div class="title">Recommended subscription</div></div>${subscriptionCard(r.subscription_recommendation)}</section>

    ${r.conflicts.length ? `<section><div class="section-head"><div class="title">Conflicting evidence</div></div>${r.conflicts.map((c) => `<div class="notice" style="margin-bottom:8px"><b>${esc(c.topic)}</b>${c.values.map((v) => `<span>${esc(v.value)} <span class="mono-small">(${esc(v.source)})</span></span>`).join('')}<span class="mono-small">${esc(c.note)}</span></div>`).join('')}</section>` : ''}

    <section><div class="section-head"><div class="title">Report</div></div>
      ${r.final_report.sections.map((s, i) => `<details class="sec" ${i === 0 ? 'open' : ''}><summary><span>${i + 1}. ${esc(s.title)}</span><span class="mono-small">${s.items.length}</span></summary>
        <ul>${s.items.map((it) => `<li><span class="badge p-${esc(it.provenance)}">${esc(PROV[it.provenance] || it.provenance)}</span>
          <span>${esc(it.text)} ${refLinks(it.refs)}${it.source && !safeUrl(it.source) ? ` <span class="mono-small">— ${esc(it.source)}</span>` : ''}</span></li>`).join('') || '<li class="muted">Nothing to report.</li>'}</ul></details>`).join('')}</section>

    <section><div class="section-head"><div class="title">Findings by agent</div></div>${findingsExplorer(r)}</section>
    <section><div class="section-head"><div class="title">Sources</div></div>${sourcesList(r)}</section>
  </div>`;
}


// ---------- editor: edit details, enrich, delete, draft outreach ----------
function renderEditor() {
  const bi = customer.basic_information || {};
  const v = (x) => esc(x ?? '');
  const list = (x) => esc((x || []).join(', '));
  const es = customer.enrichment_status || {};
  const note = !es.status || es.status === 'not_run'
    ? 'Not enriched yet. Enrichment reads the company website and Wikipedia and fills only empty fields.'
    : `Last enrichment: ${esc(es.status)}${es.fields_enriched?.length ? ` · filled ${esc(es.fields_enriched.join(', '))}` : ''}${es.notes?.length ? ` · ${esc(es.notes.join(' '))}` : ''}`;
  $('editor').innerHTML = `
    <div class="section-head"><div><div class="title">Details</div><div class="sub">Edit what you know. Research uses these fields.</div></div></div>
    <form class="panel" id="edit-form" style="padding:16px;margin-bottom:32px"><div class="form-grid">
      <label class="field"><span class="label">Company name</span><input name="company_name" value="${v(customer.company_name)}" required></label>
      <label class="field"><span class="label">Domain</span><input name="domain" value="${v(customer.domain)}" placeholder="example.com"></label>
      <label class="field"><span class="label">Industry</span><input name="industry" value="${v(bi.industry)}"></label>
      <label class="field"><span class="label">Employees</span><input name="employee_count" type="number" min="0" value="${v(bi.employee_count)}"></label>
      <label class="field"><span class="label">Headquarters</span><input name="headquarters" value="${v(bi.headquarters)}"></label>
      <label class="field"><span class="label">Business model</span><input name="business_model" value="${v(bi.business_model)}"></label>
      <label class="field"><span class="label">Business maturity</span><input name="business_maturity" value="${v(bi.business_maturity)}" placeholder="early-stage, growth, established"></label>
      <label class="field"><span class="label">Countries / regions (comma separated)</span><input name="geographic_presence" value="${list(bi.geographic_presence)}"></label>
      <label class="field" style="grid-column:1/-1"><span class="label">Known technologies (comma separated)</span><input name="known_technologies" value="${list(bi.known_technologies)}"></label>
      <label class="field" style="grid-column:1/-1"><span class="label">Description</span><textarea name="description" rows="3">${v(bi.description)}</textarea></label>
      <label class="field" style="grid-column:1/-1"><span class="label">Notes</span><textarea name="notes" rows="2">${v(customer.notes)}</textarea></label></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px">
        <button class="btn" type="submit">Save details</button><button class="btn ghost" type="button" id="enrich">Enrich from web</button>
        <a class="btn ghost" href="/outreach?customer=${esc(customer.id)}">Draft outreach</a>
        <button class="btn ghost" type="button" id="delete" style="margin-left:auto">Delete customer</button></div>
      <p class="mono-small" style="margin-top:10px">${note}</p></form>`;
  const split = (t) => t.split(',').map((x) => x.trim()).filter(Boolean);
  $('edit-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    const val = (n) => f[n].value.trim();
    const emp = val('employee_count');
    const body = { company_name: val('company_name'), domain: val('domain') || null, notes: val('notes') || null,
      basic_information: { industry: val('industry') || null, employee_count: emp === '' ? null : Number(emp), description: val('description') || null,
        headquarters: val('headquarters') || null, business_model: val('business_model') || null, business_maturity: val('business_maturity') || null,
        geographic_presence: split(val('geographic_presence')), known_technologies: split(val('known_technologies')) } };
    try { await api(`/api/customers/${customerId}`, { method: 'PUT', body }); toast('Saved'); window.location.reload(); } catch (err) { toast(err.message, 'error'); }
  });
  $('enrich').addEventListener('click', async (e) => {
    setBusy(e.currentTarget, true);
    try {
      const r = await api(`/api/customers/${customerId}/enrich`, { method: 'POST' });
      toast(`Enrichment ${r.enrichment_status.status}`, r.enrichment_status.status === 'failed' ? 'error' : 'success');
      window.location.reload();
    } catch (err) { toast(err.message, 'error'); setBusy(e.currentTarget, false); }
  });
  $('delete').addEventListener('click', async () => {
    if (!window.confirm('Delete this customer together with its research and drafts? This cannot be undone.')) return;
    try { await api(`/api/customers/${customerId}`, { method: 'DELETE' }); window.location.href = '/customers'; } catch (err) { toast(err.message, 'error'); }
  });
}

init();
