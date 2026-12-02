// Shared UI helpers: escaping, icons, toasts, geometric art, formatting.
export function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function icons() {
  if (window.lucide) window.lucide.createIcons();
}

export function initials(name) {
  const parts = String(name || '?').trim().split(/\s+/);
  return ((parts[0]?.[0] || '') + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}

export function timeAgo(iso) {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

export function toast(message, type = 'success') {
  let box = document.getElementById('toasts');
  if (!box) {
    box = document.createElement('div');
    box.id = 'toasts';
    box.className = 'toasts';
    document.body.appendChild(box);
  }
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.setAttribute('role', type === 'error' ? 'alert' : 'status');
  el.innerHTML = `<span class="badge">${type === 'error' ? 'Error' : 'OK'}</span><span>${esc(message)}</span>`;
  box.appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

export function setBusy(button, busy) {
  button.disabled = busy;
  button.classList.toggle('is-busy', busy);
}

export function showFormError(el, message) {
  el.textContent = message || '';
  el.classList.toggle('show', Boolean(message));
}

let uid = 0;
/** Low-opacity SVG blueprint patterns: 'grid' | 'circles' | 'triangles' | 'hero'. */
export function geoSvg(kind) {
  const id = `p${++uid}`;
  const stroke = 'stroke="#111827" fill="none"';
  const head = '<svg viewBox="0 0 200 120" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">';
  if (kind === 'circles') {
    const rings = [14, 28, 42, 56, 70].map((r) => `<circle cx="100" cy="60" r="${r}" ${stroke} stroke-width=".4"/>`).join('');
    return `${head}${rings}<path d="M100 0V120M0 60H200" ${stroke} stroke-width=".4"/></svg>`;
  }
  if (kind === 'triangles') {
    return `${head}<defs><pattern id="${id}" width="20" height="34.64" patternUnits="userSpaceOnUse"><path d="M0 0H20M0 17.32H20M0 34.64H20M0 0L20 34.64M20 0L0 34.64" ${stroke} stroke-width=".4"/></pattern></defs><rect width="200" height="120" fill="url(#${id})"/></svg>`;
  }
  if (kind === 'hero') {
    return `${head}<defs><pattern id="${id}" width="10" height="10" patternUnits="userSpaceOnUse"><path d="M10 0H0V10" ${stroke} stroke-width=".25"/></pattern></defs>
      <rect width="200" height="120" fill="url(#${id})" opacity=".5"/>
      <g ${stroke} stroke-width=".4" opacity=".7"><circle cx="140" cy="60" r="18"/><circle cx="140" cy="60" r="34"/><circle cx="140" cy="60" r="50"/>
      <path d="M140 0V120M60 60H200"/><rect x="30" y="30" width="40" height="40"/><path d="M30 30L70 70M70 30L30 70"/><path d="M20 100L45 80L70 100Z"/></g></svg>`;
  }
  return `${head}<defs><pattern id="${id}" width="10" height="10" patternUnits="userSpaceOnUse"><path d="M10 0H0V10" ${stroke} stroke-width=".4"/></pattern></defs><rect width="200" height="120" fill="url(#${id})"/></svg>`;
}

export function emptyState({ icon, title, text, href, cta }) {
  return `<div class="empty">
    <div class="empty-icon"><i data-lucide="${esc(icon)}"></i></div>
    <div class="empty-title">${esc(title)}</div>
    <p>${esc(text)}</p>
    ${href ? `<a class="btn" href="${esc(href)}">${esc(cta)} <i data-lucide="arrow-right"></i></a>` : ''}
  </div>`;
}
