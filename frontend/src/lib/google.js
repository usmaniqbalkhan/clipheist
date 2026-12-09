// Google Identity Services ("Sign in with Google" button) on our own domain.
// Google shows "clipheist.site" instead of the Supabase address, and there is no page redirect:
// the ID token goes straight to Supabase with signInWithIdToken.
import { supabase } from './supabase.js';

const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID;
let loading = null;

export const googleAvailable = () => !!(CLIENT_ID && supabase);

function loadScript() {
  if (window.google?.accounts?.id) return Promise.resolve();
  if (!loading) {
    loading = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = 'https://accounts.google.com/gsi/client';
      s.async = true;
      s.onload = () => resolve();
      s.onerror = () => { loading = null; reject(new Error('Google sign-in could not load.')); };
      document.head.appendChild(s);
    });
  }
  return loading;
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

// Draws Google's button inside `el`. Resolves the Supabase session through onSignedIn / onError.
export async function renderGoogleButton(el, { onSignedIn, onError, width = 320 }) {
  await loadScript();
  const raw = crypto.randomUUID() + crypto.randomUUID();
  const hashed = await sha256Hex(raw);
  window.google.accounts.id.initialize({
    client_id: CLIENT_ID,
    nonce: hashed,
    use_fedcm_for_prompt: true,
    callback: async ({ credential }) => {
      clearTimeout(watch);
      // Never wait forever: a sign-in stuck behind an old session (or a slow account service) ends in a message
      // with another way in, instead of a button that seems to do nothing.
      const slow = new Promise((resolve) => setTimeout(() => resolve({ error: { message: 'Sign-in timed out' } }), 20000));
      try {
        const { data, error } = await Promise.race([
          supabase.auth.signInWithIdToken({ provider: 'google', token: credential, nonce: raw }), slow]);
        if (error || !data?.session) onError?.(error || { message: 'No session came back' });
        else onSignedIn?.(data.session);
      } catch (e) {
        onError?.(e);
      }
    },
  });
  // Google's button lives in its own frame, so a click on it is seen as this page losing focus to that frame.
  // If Google never answers after that (popup blocked, a browser setting, an extension), say so after a while.
  let watch = 0;
  const onBlur = () => setTimeout(() => {
    if (document.activeElement && el.contains(document.activeElement)) {
      clearTimeout(watch);
      watch = setTimeout(() => onError?.({ message: 'Google did not answer', stuck: true }), 45000);
    }
  }, 0);
  window.addEventListener('blur', onBlur);
  el.replaceChildren();
  window.google.accounts.id.renderButton(el, {
    type: 'standard', theme: 'filled_black', size: 'large', shape: 'pill', text: 'continue_with', logo_alignment: 'left', width,
  });
}
