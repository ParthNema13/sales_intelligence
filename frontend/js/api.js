// Thin fetch wrapper: same-origin cookies, CSRF header on writes, uniform errors.
export class ApiError extends Error {
  constructor(message, status, details, code) {
    super(message);
    this.status = status;
    this.details = details;
    this.code = code;
  }
}

function getCookie(name) {
  const hit = document.cookie.split('; ').find((c) => c.startsWith(name + '='));
  return hit ? decodeURIComponent(hit.slice(name.length + 1)) : null;
}

const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);

export async function api(path, { method = 'GET', body, redirectOn401 = true } = {}) {
  const opts = { method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    if (body instanceof FormData) {
      opts.body = body;
    } else {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
  }
  if (!SAFE.has(method)) {
    const csrf = getCookie('csrf_token');
    if (csrf) opts.headers['X-CSRF-Token'] = csrf;
  }

  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    throw new ApiError('Cannot reach the server. Check that it is running.', 0);
  }

  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && redirectOn401) {
      // Clear any stale cookie first, otherwise /login would bounce back to /dashboard.
      await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' }).catch(() => {});
      window.location.replace('/login');
      return new Promise(() => {}); // stop the caller while the page navigates
    }
    throw new ApiError(data?.error?.message || `Request failed (${res.status})`, res.status, data?.error?.details || data?.error, data?.error?.code);
  }
  return data;
}
