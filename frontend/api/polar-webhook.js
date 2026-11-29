// Polar webhook -> Supabase orders. Deployed by Vercel at <the site>/api/polar-webhook
//
// Polar signs each event (Standard Webhooks). We verify the signature, then upsert the order into
// public.orders with the Supabase secret key. A database trigger recalculates the buyer's plan and clip
// credits (see supabase/schema.sql). Server-only env vars (set in Vercel, never VITE_):
//   POLAR_WEBHOOK_SECRET, SUPABASE_URL, SUPABASE_SECRET_KEY

// Fallback if a product's metadata is missing (IDs from docs/POLAR.md).
const PRODUCTS = {
  'ff997522-b4f2-4c33-a7d0-d98b238546fa': { plan: 'starter', clips: 50 },
  'a60e64fa-bc7f-4f4a-8be9-eee07a273737': { plan: 'pro', clips: 150 },
  'c83dfb79-4eaf-48e0-832e-c99a351f8d1e': { plan: 'premium', clips: 500 },
};
const TOLERANCE_SECONDS = 300;

const b64ToBytes = (s) => {
  try { return Uint8Array.from(atob(s), (c) => c.charCodeAt(0)); } catch { return null; }
};

// Standard Webhooks verification, same rules as Polar's SDK: HMAC-SHA256 over "id.timestamp.body",
// trying the secret as UTF-8 bytes and (if it decodes) as base64.
export async function verifySignature(body, headers, secret) {
  const id = headers.get('webhook-id'), ts = headers.get('webhook-timestamp'), sigs = headers.get('webhook-signature');
  if (!secret || !id || !ts || !sigs) return false;
  const t = Number(ts);
  if (!Number.isFinite(t) || Math.abs(Date.now() / 1000 - t) > TOLERANCE_SECONDS) return false;
  const content = new TextEncoder().encode(`${id}.${Math.floor(t)}.${body}`);
  const keys = [new TextEncoder().encode(secret)];
  const decoded = b64ToBytes(secret.startsWith('whsec_') ? secret.slice(6) : secret);
  if (decoded && decoded.length) keys.push(decoded);
  for (const raw of keys) {
    const key = await crypto.subtle.importKey('raw', raw, { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
    for (const part of sigs.split(' ')) {
      const [version, sig] = part.split(',', 2);
      const bytes = version === 'v1' && sig ? b64ToBytes(sig) : null;
      if (bytes && await crypto.subtle.verify('HMAC', key, bytes, content)) return true;
    }
  }
  return false;
}

const PLANS = new Set(['starter', 'pro', 'premium']);
const normPlan = (p) => { const s = String(p ?? '').trim().toLowerCase(); return PLANS.has(s) ? s : null; };
const normClips = (c) => { const n = Number(c); return Number.isInteger(n) && n > 0 ? n : null; };

// Fully refunded? Only then are the order's clips taken back. A partial refund keeps the order (and its clips):
// Polar sends order.refunded for partial refunds too, so the order's own status and amounts decide, not the event.
export function fullyRefunded(order) {
  if (order?.status === 'refunded') return true;
  if (order?.status === 'partially_refunded') return false;
  const refunded = Number(order?.refunded_amount) || 0;
  const total = Number(order?.total_amount ?? order?.amount);
  return refunded > 0 && Number.isFinite(total) && refunded >= total;
}

// Turn a Polar order into our orders row, or null if it isn't one of our plans. A plan or clip count in the
// product's metadata is only used when it is one the database accepts; a typo there falls back to PRODUCTS.
export function toOrderRow(order) {
  const productId = order.product_id || order.product?.id;
  const meta = order.product?.metadata || {};
  const known = PRODUCTS[productId] || {};
  if ((meta.plan != null && !normPlan(meta.plan)) || (meta.clips != null && !normClips(meta.clips))) {
    console.warn('polar-webhook: bad product metadata', productId, JSON.stringify(meta).slice(0, 200));
  }
  const plan = normPlan(meta.plan) || normPlan(known.plan);
  const clips = normClips(meta.clips) || normClips(known.clips);
  const email = (order.customer?.email || order.customer_email || order.billing_email || '').toLowerCase();
  if (!plan || !clips || !email) return null;
  return {
    id: order.id,
    email,
    plan,
    clips,
    amount: order.total_amount ?? order.net_amount ?? order.amount ?? null,
    currency: order.currency || null,
    status: fullyRefunded(order) ? 'refunded' : 'paid',
    product_id: productId || null,
    polar_customer_id: order.customer_id || order.customer?.id || null,
    updated_at: new Date().toISOString(),
  };
}

// A refund always overwrites the stored order. A "paid" row only ever adds an order that is not stored yet, so an
// order.paid that arrives (or is retried) after the refund never gives the clips back.
async function upsertOrder(row) {
  const resolution = row.status === 'refunded' ? 'merge-duplicates' : 'ignore-duplicates';
  const res = await fetch(`${process.env.SUPABASE_URL}/rest/v1/orders?on_conflict=id`, {
    method: 'POST',
    headers: {
      apikey: process.env.SUPABASE_SECRET_KEY,
      'Content-Type': 'application/json',
      Prefer: `resolution=${resolution},return=minimal`,
    },
    body: JSON.stringify(row),
  });
  if (!res.ok) {
    const err = new Error(`Supabase ${res.status}: ${(await res.text()).slice(0, 300)}`);
    err.status = res.status;
    throw err;
  }
}

export async function POST(request) {
  const body = await request.text();
  if (!(await verifySignature(body, request.headers, process.env.POLAR_WEBHOOK_SECRET))) {
    return new Response('invalid signature', { status: 403 });
  }
  let event;
  try { event = JSON.parse(body); } catch { return new Response('bad json', { status: 400 }); }

  const type = event?.type;
  const order = event?.data;
  const handled = type === 'order.paid' || type === 'order.refunded' || (type === 'order.updated' && order?.status === 'refunded');
  if (!handled || !order) return new Response('ignored', { status: 202 });

  const row = toOrderRow(order);
  if (!row) {
    // possibly a paid order that needs attention by hand: logged in full, and acknowledged so Polar stops retrying
    console.error('polar-webhook: order without a known plan/clips/email', order?.id, order?.product_id || order?.product?.id,
      JSON.stringify(order?.product?.metadata || {}).slice(0, 200));
    return new Response('not a ClipHeist plan', { status: 202 });
  }
  try {
    await upsertOrder(row);
  } catch (err) {
    console.error('polar-webhook:', order?.id, err.message);
    // a row the database refuses (a check it fails) never succeeds on a retry: acknowledged and logged. Anything
    // else (the database down, a wrong key) is retried, so the order is stored once it is fixed.
    if ([400, 409, 422].includes(err.status)) return new Response('not stored', { status: 202 });
    return new Response('storage error', { status: 500 });   // Polar retries on 5xx
  }
  return new Response('ok', { status: 202 });
}

export function GET() {
  return new Response('ClipHeist Polar webhook. POST only.', { status: 405 });
}
