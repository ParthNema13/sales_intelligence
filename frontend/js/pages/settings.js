import { initShell } from '../layout.js';
import { esc, icons } from '../ui.js';

const user = await initShell({ page: 'settings', title: 'Settings' });
const rows = [
  ['Name', user.name], ['Email', user.email], ['Role', user.role],
  ['Company', user.company_name], ['Workspace ID', user.workspace_id],
  ['Member since', user.created_at ? new Date(user.created_at).toLocaleDateString() : '—'],
];
document.getElementById('content').innerHTML = `
  <div class="page-head"><div class="label">Account</div><h1 class="h-xl" style="margin-top:4px">Settings</h1>
    <p>Your account and workspace details. Profile editing arrives in a later phase.</p></div>
  <div class="panel kv">${rows.map(([k, v]) => `<div class="label" style="display:flex;align-items:center">${esc(k)}</div><div>${esc(v)}</div>`).join('')}</div>`;
icons();
