import { api } from '../api.js';
import { initShell } from '../layout.js';
import { emptyState, esc, icons, timeAgo, toast } from '../ui.js';

await initShell({ page: 'research', title: 'Research Reports' });
const content = document.getElementById('content');
content.innerHTML = `<div class="page-head"><div class="label">Research</div><h1 class="h-xl" style="margin-top:4px">Research reports</h1>
  <p>Every report in this workspace. Open one to read it; run new research from a customer page.</p></div><div class="panel" id="list"><div class="empty"><div class="spinner"></div></div></div>`;
try {
  const { items } = await api('/api/research');
  const box = document.getElementById('list');
  box.innerHTML = items.length
    ? `<table class="tbl"><thead><tr><th class="label">Report</th><th class="label">Customer</th><th class="label">Type</th><th class="label">Status</th><th class="label">Fit</th><th class="label">Plan</th><th class="label">Created</th></tr></thead><tbody>
      ${items.map((r) => `<tr data-href="/customers/${esc(r.customer_id)}?report=${esc(r.id)}"><td><span class="badge">${esc(r.report_reference_id)}</span></td><td><b>${esc(r.customer_name || '—')}</b></td>
        <td><span class="badge">${esc(r.research_type)}</span>${r.simulated ? ' <span class="badge solid">simulated</span>' : ''}</td>
        <td><span class="badge ${r.status === 'completed' ? 'solid' : ''}">${esc(r.status)}</span></td>
        <td>${r.fit_overall != null ? `${r.fit_overall.toFixed(1)} <span class="mono-small">${esc(r.fit_band)}</span>` : '—'}</td>
        <td>${esc(r.recommended_plan || '—')}</td><td class="mono-small">${esc(timeAgo(r.created_at))}</td></tr>`).join('')}</tbody></table>`
    : emptyState({ icon: 'file-search', title: 'No research reports yet', text: 'Open a customer and run General or Detailed research.', href: '/customers', cta: 'Go to customers' });
  box.querySelectorAll('tbody tr').forEach((tr) => tr.addEventListener('click', () => { window.location.href = tr.dataset.href; }));
} catch (err) { toast(err.message, 'error'); }
icons();
