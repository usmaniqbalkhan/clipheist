import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { supabase } from '../lib/supabase.js';
import { googleAvailable } from '../lib/google.js';
import JoinModal from './JoinModal.jsx';

// Who is signed in (Google via Supabase) and their ClipHeist profile: plan and clip credits.
const AuthCtx = createContext(null);
const AFTER_LOGIN = 'ch-after-login';
const TO_APP = 'ch-to-app';
// Where the clipping app lives: VITE_APP_URL, set in Vercel (a local run points it at http://127.0.0.1:8765).
// There is no built-in address: the old one belongs to someone else now.
// The landing page (a separate site); signing out in the app ends there. Empty: stay on this site.
export const LANDING = (import.meta.env.VITE_LANDING_URL ?? 'https://clipheist-landing-preview.vercel.app').replace(/\/+$/, '');
export const APP_HOME = (import.meta.env.VITE_APP_URL || '').replace(/\/+$/, '');
// The app's address as people read it, e.g. app.example.com
export const APP_HOST = APP_HOME.replace(/^https?:\/\//, '') || 'the clipping app';

// Into the clipping app, signed in: the app checks this Supabase session and opens its own, so nobody signs in twice.
// The token travels in the #fragment, which browsers never send to any server or log.
// A video link pasted on the landing page arrives as /start?site=<link> (or ?link=). It is kept here, across Google's
// sign-in redirect, and handed to the app, which puts it in its link box ready to clip.
const PASTED = 'ch_pasted_link';
export function keepPastedLink() {
  try {
    const q = new URLSearchParams(window.location.search);
    const v = (q.get('site') || q.get('link') || '').trim();
    if (v) sessionStorage.setItem(PASTED, v.slice(0, 300));
  } catch { /* storage blocked */ }
}
function takePastedLink() {
  try { const v = sessionStorage.getItem(PASTED) || ''; sessionStorage.removeItem(PASTED); return v; } catch { return ''; }
}

// A plan picked on the landing page (/pricing?buy=pro), kept for 15 minutes across sign-in, Google's page included.
// While one is waiting, signing in ends on that plan's checkout, never in the app.
const BUY_KEY = 'ch_buy_plan';
export function pendingBuy() {
  try {
    const v = JSON.parse(sessionStorage.getItem(BUY_KEY) || 'null');
    return v && Date.now() - v.at < 15 * 60 * 1000 ? String(v.plan || '') : '';
  } catch { return ''; }
}
export function setPendingBuy(plan) {
  try {
    if (plan) sessionStorage.setItem(BUY_KEY, JSON.stringify({ plan, at: Date.now() }));
    else sessionStorage.removeItem(BUY_KEY);
  } catch { /* storage blocked */ }
}

export async function goToApp(next = '/app') {
  if (next === '/app') {
    const link = takePastedLink();
    const withLink = link ? `/app?link=${encodeURIComponent(link)}` : '';
    if (withLink && withLink.length <= 195) next = withLink;   // the app takes a next address of up to 200 characters
  }
  let token = '';
  try { token = (await supabase?.auth.getSession())?.data?.session?.access_token || ''; } catch { /* no session */ }
  window.location.href = token ? `${APP_HOME}/sso#t=${encodeURIComponent(token)}&next=${encodeURIComponent(next)}` : APP_HOME;
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null);
  const [profile, setProfile] = useState(null);
  const [ready, setReady] = useState(!supabase);
  const [joinOpen, setJoinOpen] = useState(false);
  const [toApp, setToApp] = useState(false);

  const loadProfile = useCallback(async (s) => {
    if (!supabase || !s?.user) { setProfile(null); return; }
    // The profile row is created by a database trigger on first sign-in; retry briefly in case it lags.
    for (let i = 0; i < 3; i++) {
      const { data } = await supabase.from('profiles').select('plan, clips_total, clips_used, full_name, email').eq('id', s.user.id).maybeSingle();
      if (data) { setProfile(data); return; }
      await new Promise((r) => setTimeout(r, 600));
    }
    setProfile(null);
  }, []);

  useEffect(() => {
    if (!supabase) return undefined;
    let alive = true;
    // Signed out in the app: sign out here too, so the two never disagree.
    const params = new URLSearchParams(window.location.search);
    if (params.has('signout')) {
      params.delete('signout');
      window.history.replaceState(null, '', window.location.pathname + (params.toString() ? `?${params}` : '') + window.location.hash);
      // Signed out in the app: out of the website too, then back to the landing page people came in from.
      supabase.auth.signOut().finally(() => {
        if (LANDING) { window.location.replace(LANDING); return; }
        if (alive) { setSession(null); setProfile(null); setReady(true); }
      });
      return () => { alive = false; };
    }
    supabase.auth.getSession().then(({ data }) => {
      if (!alive) return;
      setSession(data.session); setReady(true); loadProfile(data.session);
    });
    const { data: sub } = supabase.auth.onAuthStateChange((_event, s) => {
      setSession(s); setReady(true); loadProfile(s);
    });
    return () => { alive = false; sub.subscription.unsubscribe(); };
  }, [loadProfile]);

  // After coming back from Google: tidy the address bar and jump to where the user started.
  useEffect(() => {
    if (!session) return;
    const url = new URL(window.location.href);
    if (url.searchParams.has('code')) {
      url.searchParams.delete('code');
      window.history.replaceState(null, '', url.pathname + url.search + url.hash);
    }
    let y = null;
    let go = false;
    try {
      y = sessionStorage.getItem(AFTER_LOGIN); sessionStorage.removeItem(AFTER_LOGIN);
      go = sessionStorage.getItem(TO_APP) === '1'; sessionStorage.removeItem(TO_APP);
    } catch { /* storage blocked */ }
    if (go && !pendingBuy()) { goToApp(); return; }
    if (y !== null && Number(y) > 0) setTimeout(() => window.scrollTo({ top: Number(y), behavior: 'instant' }), 500);
  }, [session]);

  // Fallback only (Google's button failed to load): full-page Google sign-in through Supabase,
  // coming back to the same page and scroll position.
  const signInRedirect = useCallback(async (opts = {}) => {
    if (!supabase) return;
    try {
      sessionStorage.setItem(AFTER_LOGIN, String(Math.round(window.scrollY)));
      if (opts.toApp) sessionStorage.setItem(TO_APP, '1');
    } catch { /* storage blocked */ }
    await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: { redirectTo: window.location.origin + window.location.pathname },
    });
  }, []);

  // Normal path: open the join window (plan choice + Google button, no page redirect).
  // toApp: "Start clipping" was pressed, so go on to the clipping app once signed in.
  const signIn = useCallback((opts = {}) => {
    setToApp(!!opts.toApp);
    if (googleAvailable()) setJoinOpen(true);
    else signInRedirect(opts);
  }, [signInRedirect]);

  const savePlanChoice = useCallback(async (plan) => {
    if (!supabase || !plan) return;
    await supabase.rpc('set_interested_plan', { p_plan: plan });
  }, []);

  const signOut = useCallback(async () => {
    if (supabase) await supabase.auth.signOut();
    setProfile(null);
  }, []);

  const value = { ready, session, user: session?.user ?? null, profile, signIn, signInRedirect, signOut, savePlanChoice, enabled: !!supabase };
  return (
    <AuthCtx.Provider value={value}>
      {children}
      {joinOpen && <JoinModal toApp={toApp} onClose={() => setJoinOpen(false)} />}
    </AuthCtx.Provider>
  );
}

export const useAuth = () => useContext(AuthCtx);

export const PLAN_NAMES = { free: 'Free trial', starter: 'Starter', pro: 'Pro', premium: 'Premium' };
export const clipsLeft = (p) => (p ? Math.max(0, p.clips_total - p.clips_used) : 0);
