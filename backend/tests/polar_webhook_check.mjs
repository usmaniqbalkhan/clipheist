// Runs the website's Polar webhook (frontend/api/polar-webhook.js) with signed events and a stand-in Supabase.
// Called by tests/test_polar_webhook.py; prints PASS/FAIL lines like the other tests.
import { createHmac } from 'node:crypto';
import { pathToFileURL } from 'node:url';

const hook = await import(pathToFileURL(process.argv[2]).href);
const SECRET = 'whsec_' + Buffer.from('test-secret-for-polar').toString('base64');
process.env.POLAR_WEBHOOK_SECRET = SECRET;
process.env.SUPABASE_URL = 'https://db.example.invalid';
process.env.SUPABASE_SECRET_KEY = 'k';

let fails = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : `   got ${JSON.stringify(got)}`));
  if (!ok) fails++;
};

// the stand-in database: one table of orders, with the same "on conflict" rules PostgREST follows
const rows = {};
let answer = null;          // set to a status to make the database refuse
globalThis.fetch = async (url, init) => {
  if (answer) return new Response('check constraint', { status: answer });
  const row = JSON.parse(init.body);
  const prefer = init.headers.Prefer;
  if (rows[row.id] && prefer.includes('ignore-duplicates')) return new Response(null, { status: 201 });
  rows[row.id] = { ...(rows[row.id] || {}), ...row };
  return new Response(null, { status: 201 });
};
console.warn = () => {};
console.error = () => {};

const send = async (type, data) => {
  const body = JSON.stringify({ type, data });
  const id = 'msg_' + Math.random().toString(36).slice(2), ts = Math.floor(Date.now() / 1000);
  const sig = createHmac('sha256', Buffer.from(SECRET.slice(6), 'base64')).update(`${id}.${ts}.${body}`).digest('base64');
  const r = await hook.POST(new Request('https://site.example/api/polar-webhook', {
    method: 'POST', body, headers: { 'webhook-id': id, 'webhook-timestamp': String(ts), 'webhook-signature': `v1,${sig}` } }));
  return [r.status, await r.text()];
};
const PRO = 'a60e64fa-bc7f-4f4a-8be9-eee07a273737';
const order = (id, extra = {}) => ({ id, product_id: PRO, customer: { email: 'Buyer@Example.com' }, total_amount: 3500,
  currency: 'usd', status: 'paid', refunded_amount: 0, ...extra });

check('a paid order is stored as paid', [await send('order.paid', order('o1')), rows.o1?.status, rows.o1?.clips], [[202, 'ok'], 'paid', 150]);
await send('order.refunded', order('o1', { status: 'partially_refunded', refunded_amount: 500 }));
check('a partial refund keeps the order and its clips', rows.o1.status, 'paid');
await send('order.refunded', order('o1', { status: 'refunded', refunded_amount: 3500 }));
check('a full refund takes the clips back', rows.o1.status, 'refunded');
await send('order.paid', order('o1'));
check('an order.paid that comes late (or is retried) never undoes the refund', rows.o1.status, 'refunded');
await send('order.refunded', order('o1', { status: 'partially_refunded', refunded_amount: 500 }));
check('...nor does a late partial refund', rows.o1.status, 'refunded');
await send('order.refunded', order('o2', { status: undefined, refunded_amount: 3500 }));
check('a refund of the whole amount counts as full when no status is sent', rows.o2.status, 'refunded');

const gold = order('o3', { product_id: 'unknown-product', product: { id: 'unknown-product', metadata: { plan: 'gold', clips: 40 } } });
check('an unknown plan in the metadata is acknowledged, not retried for ever', [await send('order.paid', gold), rows.o3], [[202, 'not a ClipHeist plan'], undefined]);
const typo = order('o4', { product: { id: PRO, metadata: { plan: 'Pro ', clips: 'lots' } } });
await send('order.paid', typo);
check('a known product with a typo in its metadata uses its own plan and clips', [rows.o4?.plan, rows.o4?.clips], ['pro', 150]);
answer = 400;
check('a row the database refuses is a failed delivery, so Polar retries and shows it (never dropped quietly)', await send('order.paid', order('o5')), [500, 'storage error']);
answer = 503;
check('the database down: Polar is asked to retry', (await send('order.paid', order('o6')))[0], 500);
answer = null;
check('an unsigned event is refused', (await hook.POST(new Request('https://x/api', { method: 'POST', body: '{}' }))).status, 403);

console.log(fails ? `${fails} FAILED` : 'ALL PASSED');
process.exit(fails ? 1 : 0);
