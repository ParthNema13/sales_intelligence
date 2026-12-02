// Renders the persistent sidebar + sticky header and returns the signed-in user.
import { api } from './api.js';
import { esc, icons, initials } from './ui.js';

const NAV = [
  { group: 'Main Menu', items: [
    { key: 'dashboard', label: 'Dashboard', href: '/dashboard', icon: 'layout-dashboard' },
    { key: 'company', label: 'Company Information', href: '/company', icon: 'building-2' },
  ] },
  { group: 'Customers', items: [
    { key: 'customers', label: 'Customers', href: '/customers', icon: 'users' },
    { key: 'research', label: 'Research Reports', href: '/research', icon: 'file-search' },
    { key: 'outreach', label: 'Generate Outreach', href: '/outreach', icon: 'send' },
  ] },
  { group: 'Management', items: [
    { key: 'settings', label: 'Settings', href: '/settings', icon: 'settings' },
  ] },
];

export async function initShell({ page, title, crumbs }) {
  const user = await api('/api/auth/me');

  const sidebar = document.getElementById('sidebar');
  sidebar.innerHTML = `
    <div class="brand">
      <div class="brand-icon"><i data-lucide="crosshair"></i></div>
      <div class="brand-text"><span class="label">B2B Platform</span><span class="brand-title">Sales Intelligence</span></div>
    </div>
    <nav class="nav" aria-label="Main">
      ${NAV.map((g) => `<div class="nav-group"><div class="label">${g.group}</div>${g.items.map((i) =>
        `<a class="nav-item ${i.key === page ? 'active' : ''}" href="${i.href}" ${i.key === page ? 'aria-current="page"' : ''}><i data-lucide="${i.icon}"></i>${i.label}</a>`).join('')}</div>`).join('')}
    </nav>
    <div class="nav-foot"><button class="nav-item" id="logout" type="button"><i data-lucide="log-out"></i>Logout</button></div>`;

  document.getElementById('header').innerHTML = `
    <div class="header-left">
      <button class="menu-btn" id="menu-btn" type="button" aria-label="Open navigation"><i data-lucide="menu"></i></button>
      <nav class="crumbs" aria-label="Breadcrumb">
        ${(crumbs && crumbs.length ? crumbs : [{ label: user.company_name }, { label: title }]).map((c, i, a) =>
          (i ? '<i data-lucide="chevron-right"></i>' : '') + (c.href ? `<a href="${esc(c.href)}">${esc(c.label)}</a>` : `<span class="${i === a.length - 1 ? 'current' : ''}">${esc(c.label)}</span>`)).join('')}
      </nav>
    </div>
    <div class="header-right">
      <form class="search" id="search" role="search"><i data-lucide="search"></i>
        <input name="q" type="search" placeholder="Search customers" aria-label="Search customers" autocomplete="off"></form>
      <div class="profile">
        <div class="profile-text"><span class="profile-name">${esc(user.name)}</span><span class="profile-co">${esc(user.company_name)}</span></div>
        <div class="avatar" title="${esc(user.email)}">${esc(initials(user.name))}</div>
      </div>
    </div>`;

  const scrim = document.createElement('div');
  scrim.className = 'scrim';
  document.body.appendChild(scrim);
  const setOpen = (open) => document.body.classList.toggle('nav-open', open);
  document.getElementById('menu-btn').addEventListener('click', () => setOpen(true));
  scrim.addEventListener('click', () => setOpen(false));

  document.getElementById('logout').addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST', redirectOn401: false }); } finally { window.location.replace('/login'); }
  });
  document.getElementById('search').addEventListener('submit', (e) => {
    e.preventDefault();
    const q = new FormData(e.target).get('q').toString().trim();
    window.location.href = q ? `/customers?q=${encodeURIComponent(q)}` : '/customers';
  });

  icons();
  return user;
}
