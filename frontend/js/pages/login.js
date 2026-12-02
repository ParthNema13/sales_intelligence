import { api } from '../api.js';
import { icons, setBusy, showFormError } from '../ui.js';

icons();
const form = document.getElementById('login-form');
const errorBox = document.getElementById('form-error');
const button = form.querySelector('button[type="submit"]');

form.addEventListener('submit', async (e) => {
  e.preventDefault();
  showFormError(errorBox, '');
  const data = new FormData(form);
  setBusy(button, true);
  try {
    await api('/api/auth/login', {
      method: 'POST', redirectOn401: false,
      body: { email: data.get('email').toString().trim(), password: data.get('password') },
    });
    window.location.replace('/dashboard');
  } catch (err) {
    showFormError(errorBox, err.message);
    setBusy(button, false);
  }
});
