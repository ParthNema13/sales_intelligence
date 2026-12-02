import { api } from '../api.js';
import { initShell } from '../layout.js';
import { emptyState, esc, icons, setBusy, timeAgo, toast } from '../ui.js';

await initShell({ page: 'customers', title: 'Customers' });
const content = document.getElementById('content');
const q = new URLSearchParams(location.search).get('q') || '';

content.innerHTML = `
  <div class="page-head" style="display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap">
    <div><div class="label">Customers</div><h1 class="h-xl" style="margin-top:4px">Prospects</h1>
      <p>Add the companies you want to sell to. Enrich them from the web, research them, then draft outreach.</p></div>
    <button class="btn" id="toggle-add" type="button"><i data-lucide="plus"></i>Add customer</button></div>
  <form class="panel" id="add-form" style="padding:16px;display:none;margin-bottom:16px">
    <div class="form-grid">
      <label class="field"><span class="label">Company name</span><input name="company_name" required maxlength="150"></label>
      <label class="field"><span class="label">Website domain</span><input name="domain" placeholder="example.com" maxlength="200"></label>
      <label class="field"><span class="label">Country</span><input name="country" maxlength="80"></label>
      <label class="field"><span class="label">External company ID (optional)</span><input name="external_company_id" maxlength="100"></label>
      <label class="field" style="grid-column:1/-1"><span class="label">Notes</span><input name="notes" maxlength="2000"></label></div>
    <div style="margin-top:14px"><button class="btn" type="submit">Create customer</button></div></form>
  <div class="panel" id="list"><div class="empty"><div class="spinner"></div></div></div>`;
icons();

document.getElementById('toggle-add').addEventListener('click', () => {
  const f = document.getElementById('add-form');
  f.style.display = f.style.display === 'none' ? 'block' : 'none';
});
document.getElementById('add-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector('button[type=submit]');
  const data = Object.fromEntries(new FormData(e.target));
  Object.keys(data).forEach((k) => { if (k !== 'company_name' && data[k].trim() === '') data[k] = null; });
  setBusy(btn, true);
  try {
    const c = await api('/api/customers', { method: 'POST', body: data });
    window.location.href = `/customers/${c.id}`;
  } catch (err) { toast(err.message, 'error'); setBusy(btn, false); }
});

async function load() {
  const box = document.getElementById('list');
  try {
    const { items } = await api(`/api/customers${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    if (!items.length) {
      box.innerHTML = emptyState({ icon: 'users', title: q ? 'No customers match your search' : 'No customers yet',
        text: q ? `Nothing matched "${q}".` : 'Press "Add customer" to create your first prospect.' });
      icons();
      return;
    }
    box.innerHTML = `<table class="tbl"><thead><tr><th class="label">Ref</th><th class="label">Company</th><th class="label">Industry</th><th class="label">Employees</th><th class="label">Added</th><th></th></tr></thead><tbody>
      ${items.map((c) => `<tr data-id="${esc(c.id)}"><td><span class="badge">${esc(c.customer_reference_id)}</span></td>
        <td><b>${esc(c.company_name)}</b>${c.is_sample_data ? ' <span class="badge solid">sample</span>' : ''}<div class="mono-small">${esc(c.domain || '')}</div></td>
        <td>${esc(c.basic_information?.industry || '—')}</td>
        <td>${c.basic_information?.employee_count != null ? Number(c.basic_information.employee_count).toLocaleString() : '—'}</td>
        <td class="mono-small">${esc(timeAgo(c.created_at))}</td>
        <td><button class="btn ghost sm" data-del="${esc(c.id)}" type="button">Delete</button></td></tr>`).join('')}</tbody></table>`;
    box.querySelectorAll('tbody tr').forEach((tr) => tr.addEventListener('click', () => { window.location.href = `/customers/${tr.dataset.id}`; }));
    box.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      if (!window.confirm('Delete this customer together with its research and drafts? This cannot be undone.')) return;
      try { await api(`/api/customers/${b.dataset.del}`, { method: 'DELETE' }); toast('Customer deleted'); load(); } catch (err) { toast(err.message, 'error'); }
    }));
  } catch (err) { toast(err.message, 'error'); }
}
load();
