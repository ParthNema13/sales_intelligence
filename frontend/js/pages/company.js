import { api } from '../api.js';
import { initShell } from '../layout.js';
import { esc, icons, setBusy, toast } from '../ui.js';

await initShell({ page: 'company', title: 'Company Information' });
const content = document.getElementById('content');
let state = await api('/api/company');
let notes = [];

const emptyProduct = () => ({ name: '', description: '', problems_solved: [], key_features: [], target_use_cases: [], competitive_advantages: [], integrations: [] });
const emptyPlan = () => ({ name: '', price: null, currency: 'USD', billing_frequency: 'monthly', included_features: [], usage_limits: {}, min_employees: null, max_employees: null, intended_customer_size: '', ideal_use_cases: [], upgrade_conditions: '', included_products: [] });

function setPath(obj, path, value) {
  const keys = path.split('.');
  let cur = obj;
  for (let i = 0; i < keys.length - 1; i += 1) {
    const k = keys[i];
    if (cur[k] === undefined || cur[k] === null) cur[k] = /^\d+$/.test(keys[i + 1]) ? [] : {};
    cur = cur[k];
  }
  cur[keys[keys.length - 1]] = value;
}
const getPath = (obj, path) => path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), obj);

function input(path, label, kind = 'text', opts = {}) {
  const v = getPath(state, path);
  const head = `<label class="field" ${opts.wide ? 'style="grid-column:1/-1"' : ''}><span class="label">${label}</span>`;
  if (kind === 'list') return `${head}<textarea data-path="${path}" data-kind="list" rows="3" placeholder="one per line">${esc((v || []).join('\n'))}</textarea></label>`;
  if (kind === 'area') return `${head}<textarea data-path="${path}" data-kind="text" rows="${opts.rows || 3}">${esc(v ?? '')}</textarea></label>`;
  if (kind === 'number') return `${head}<input data-path="${path}" data-kind="number" type="number" step="any" min="0" value="${v ?? ''}"></label>`;
  if (kind === 'select') return `${head}<select data-path="${path}" data-kind="text">${opts.options.map((o) => `<option ${o === v ? 'selected' : ''}>${o}</option>`).join('')}</select></label>`;
  return `${head}<input data-path="${path}" data-kind="text" value="${esc(v ?? '')}"></label>`;
}

function collect() {
  const out = { products: [], subscription_plans: [], icp: {}, sales_strategy: {}, markets: [] };
  content.querySelectorAll('[data-path]').forEach((el) => {
    let v = el.value;
    if (el.dataset.kind === 'list') v = v.split('\n').map((s) => s.trim()).filter(Boolean);
    else if (el.dataset.kind === 'number') v = v.trim() === '' ? null : Number(v);
    else v = v.trim();
    setPath(out, el.dataset.path, v);
  });
  return out;
}

const products = () => (state.products || []).map((p, i) => `
  <div class="mini-card"><div class="label">Product ${i + 1}</div><div class="form-grid">
    ${input(`products.${i}.name`, 'Name')}${input(`products.${i}.description`, 'Description', 'area', { rows: 2 })}
    ${input(`products.${i}.problems_solved`, 'Problems solved', 'list')}${input(`products.${i}.key_features`, 'Key features', 'list')}
    ${input(`products.${i}.target_use_cases`, 'Target use cases', 'list')}${input(`products.${i}.competitive_advantages`, 'Competitive advantages', 'list')}
    ${input(`products.${i}.integrations`, 'Supported integrations', 'list')}</div>
    <div><button class="btn ghost sm" type="button" data-remove="products" data-i="${i}">Remove product</button></div></div>`).join('');

const plans = () => (state.subscription_plans || []).map((p, i) => `
  <div class="mini-card"><div class="label">Plan ${i + 1}</div><div class="form-grid">
    ${input(`subscription_plans.${i}.name`, 'Plan name')}${input(`subscription_plans.${i}.price`, 'Price', 'number')}
    ${input(`subscription_plans.${i}.currency`, 'Currency')}${input(`subscription_plans.${i}.billing_frequency`, 'Billing', 'select', { options: ['monthly', 'quarterly', 'annual', 'one_time'] })}
    ${input(`subscription_plans.${i}.min_employees`, 'Intended customer size: min employees', 'number')}${input(`subscription_plans.${i}.max_employees`, 'Intended customer size: max employees', 'number')}
    ${input(`subscription_plans.${i}.usage_limits.max_employees`, 'Hard limit: max employees (optional)', 'number')}${input(`subscription_plans.${i}.intended_customer_size`, 'Intended customer (text)')}
    ${input(`subscription_plans.${i}.included_features`, 'Included features', 'list')}${input(`subscription_plans.${i}.included_products`, 'Included products (blank = all)', 'list')}
    ${input(`subscription_plans.${i}.ideal_use_cases`, 'Ideal use cases', 'list')}${input(`subscription_plans.${i}.upgrade_conditions`, 'Upgrade conditions', 'area', { rows: 2 })}</div>
    <div><button class="btn ghost sm" type="button" data-remove="subscription_plans" data-i="${i}">Remove plan</button></div></div>`).join('');

function render() {
  const gaps = [];
  if (!(state.products || []).length) gaps.push('Add at least one product.');
  if (!(state.subscription_plans || []).length) gaps.push('Add at least one subscription plan.');
  content.innerHTML = `
    <div class="page-head"><div class="label">Company</div><h1 class="h-xl" style="margin-top:4px">Company Information</h1>
      <p>Describe what you sell, who you sell to and how you price it. Research and outreach are built on this profile. Fill the form, or extract a draft from a PDF/DOCX and review it.</p></div>
    ${gaps.length ? `<div class="notice" style="margin-bottom:16px"><b>Not ready for research yet.</b><span>${gaps.join(' ')}</span></div>` : ''}
    <div class="panel" style="padding:16px;display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:16px">
      <input type="file" id="doc" accept=".pdf,.docx" class="mono-small">
      <button class="btn ghost sm" id="upload" type="button">Extract from document</button>
      <span class="mono-small">Needs an AI model. Only values stated in the document are kept. Nothing is saved until you press Save.</span></div>
    ${notes.length ? `<div class="notice soft" style="margin-bottom:16px"><b>Review the extraction</b>${notes.map((n) => `<span>• ${esc(n)}</span>`).join('')}</div>` : ''}
    <form id="form" class="panel" style="padding:20px;display:flex;flex-direction:column;gap:20px" novalidate>
      <fieldset class="sec-block"><legend class="label">Basic information</legend><div class="form-grid">
        ${input('company_name', 'Company name')}${input('website', 'Website')}${input('industry', 'Industry')}${input('headquarters', 'Headquarters')}
        ${input('year_established', 'Year established', 'number')}${input('employee_count', 'Employees', 'number')}${input('company_stage', 'Company stage')}${input('markets', 'Geographic markets served', 'list')}
        ${input('company_description', 'Description', 'area', { wide: true })}</div></fieldset>
      <fieldset class="sec-block"><legend class="label">Products and services</legend>${products()}<div><button class="btn ghost sm" type="button" id="add-product">Add product</button></div></fieldset>
      <fieldset class="sec-block"><legend class="label">Pricing and subscription plans</legend>${plans()}<div><button class="btn ghost sm" type="button" id="add-plan">Add plan</button></div></fieldset>
      <fieldset class="sec-block"><legend class="label">Ideal customer profile</legend><div class="form-grid">
        ${input('icp.target_industries', 'Target industries', 'list')}${input('icp.target_regions', 'Target regions', 'list')}
        ${input('icp.min_employees', 'Target employees: min', 'number')}${input('icp.max_employees', 'Target employees: max', 'number')}
        ${input('icp.target_business_models', 'Business models', 'list')}${input('icp.target_business_maturity', 'Business maturity (e.g. growth, established)', 'list')}
        ${input('icp.decision_makers', 'Typical decision-makers', 'list')}${input('icp.pain_points', 'Common customer pain points', 'list')}</div></fieldset>
      <fieldset class="sec-block"><legend class="label">Sales strategy</legend><div class="form-grid">
        ${input('sales_strategy.value_proposition', 'Main value proposition', 'area', { wide: true })}
        ${input('sales_strategy.main_selling_points', 'Main selling points', 'list')}${input('sales_strategy.common_objections', 'Common objections', 'list')}
        ${input('sales_strategy.competitor_alternatives', 'Competitor alternatives', 'list')}${input('sales_strategy.preferred_tone', 'Preferred tone')}
        ${input('sales_strategy.desired_call_to_action', 'Desired call to action', 'text', { wide: true })}</div></fieldset>
      <div><button class="btn" id="save" type="submit">Save company profile</button></div>
    </form>`;

  content.querySelector('#add-product').addEventListener('click', () => { state = collect(); state.products.push(emptyProduct()); render(); });
  content.querySelector('#add-plan').addEventListener('click', () => { state = collect(); state.subscription_plans.push(emptyPlan()); render(); });
  content.querySelectorAll('[data-remove]').forEach((b) => b.addEventListener('click', () => { state = collect(); state[b.dataset.remove].splice(Number(b.dataset.i), 1); render(); }));
  content.querySelector('#upload').addEventListener('click', upload);
  content.querySelector('#form').addEventListener('submit', save);
  icons();
}

async function upload(e) {
  const file = content.querySelector('#doc').files[0];
  if (!file) { toast('Choose a PDF or DOCX file first', 'error'); return; }
  const fd = new FormData();
  fd.append('file', file);
  const btn = e.currentTarget;
  setBusy(btn, true);
  try {
    const r = await api('/api/company/upload', { method: 'POST', body: fd });
    state = { ...collect(), ...r.draft };
    notes = [...(r.notes || []), ...(r.missing?.length ? [`Still missing: ${r.missing.join(', ')}`] : [])];
    toast('Extracted. Review the values, then save.');
    render();
  } catch (err) { toast(err.message, 'error'); } finally { setBusy(btn, false); }
}

async function save(e) {
  e.preventDefault();
  const btn = content.querySelector('#save');
  setBusy(btn, true);
  try {
    state = await api('/api/company', { method: 'PUT', body: collect() });
    notes = [];
    toast('Company profile saved');
    render();
  } catch (err) { toast(err.message, 'error'); } finally { setBusy(btn, false); }
}

render();
