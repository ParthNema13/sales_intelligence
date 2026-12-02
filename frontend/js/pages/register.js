import { api } from '../api.js';
import { icons, setBusy, showFormError } from '../ui.js';

icons();
const form = document.getElementById('register-form');
const errorBox = document.getElementById('form-error');
const button = form.querySelector('button[type="submit"]');

form.addEventListener('submit', async (e) => {
  e.preventDefault();
  showFormError(errorBox, '');
  const d = new FormData(form);
  const password = d.get('password').toString();
  if (password.length < 8) {
    showFormError(errorBox, 'Password must be at least 8 characters.');
    return;
  }
  setBusy(button, true);
  try {
    await api('/api/auth/register', {
      method: 'POST', redirectOn401: false,
      body: {
        name: d.get('name').toString().trim(),
        company_name: d.get('company_name').toString().trim(),
        email: d.get('email').toString().trim(),
        password,
      },
    });
    window.location.replace('/dashboard');
  } catch (err) {
    showFormError(errorBox, err.message);
    setBusy(button, false);
  }
});
