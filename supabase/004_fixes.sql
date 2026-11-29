-- ClipHeist: closing three gaps in schema.sql.
-- Paste into Supabase -> SQL Editor -> Run (after schema.sql, 002 and 003). Safe to run more than once.
--
-- 1. recalc_profile could be called by anyone through the API (functions are open to PUBLIC unless taken away).
-- 2. Deleting an order did not recalculate the buyer's plan and clips.
-- 3. A sign-up failed ("Database error saving new user") when a profile row already held that email
--    (for example an account whose email was changed, or deleted and made again).
-- 4. Safety net for the Polar webhook: an order once refunded stays refunded, whatever arrives later.

-- ---------------------------------------------------------------- 1. only the server may recalculate
revoke all on function public.recalc_profile(text) from public, anon, authenticated;
grant execute on function public.recalc_profile(text) to service_role;
revoke all on function public.on_order_change() from public, anon, authenticated;
revoke all on function public.on_new_user() from public, anon, authenticated;

-- ---------------------------------------------------------------- 2. recalculate on insert, update and delete
create or replace function public.on_order_change()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  if tg_op = 'DELETE' then
    perform recalc_profile(old.email);
    return old;
  end if;
  perform recalc_profile(new.email);
  if tg_op = 'UPDATE' and lower(old.email) <> lower(new.email) then
    perform recalc_profile(old.email);
  end if;
  return new;
end $$;
revoke all on function public.on_order_change() from public, anon, authenticated;

drop trigger if exists orders_recalc on public.orders;
create trigger orders_recalc after insert or update or delete on public.orders
  for each row execute function public.on_order_change();

-- ---------------------------------------------------------------- 3. sign-up never fails over an old profile email
-- A profile left holding this email by another account (its user changed email or was removed) gives the email
-- up: it is renamed to a placeholder that can never be anyone's address. Its plan and clips stay on its own row;
-- they are never moved to the new account. The new account then gets its profile as usual.
create or replace function public.on_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  begin
    insert into profiles (id, email, full_name, avatar_url)
    values (new.id, lower(new.email),
            coalesce(new.raw_user_meta_data->>'full_name', new.raw_user_meta_data->>'name'),
            new.raw_user_meta_data->>'avatar_url')
    on conflict (id) do nothing;
  exception when unique_violation then
    update profiles set email = 'stale+' || id::text || '@invalid', updated_at = now()
     where lower(email) = lower(new.email) and id <> new.id;
    insert into profiles (id, email, full_name, avatar_url)
    values (new.id, lower(new.email),
            coalesce(new.raw_user_meta_data->>'full_name', new.raw_user_meta_data->>'name'),
            new.raw_user_meta_data->>'avatar_url')
    on conflict (id) do nothing;
  end;

  insert into waitlist (email, source, user_id)
  values (lower(new.email), 'google', new.id)
  on conflict (email) do update set user_id = excluded.user_id;

  perform recalc_profile(new.email);          -- paid before signing in? plan applies now
  return new;
end $$;
revoke all on function public.on_new_user() from public, anon, authenticated;

-- ...and a person who changes their email keeps their profile matched to it (the app finds profiles by email)
create or replace function public.on_user_email_change()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  update profiles set email = 'stale+' || id::text || '@invalid', updated_at = now()
   where lower(email) = lower(new.email) and id <> new.id;
  update profiles set email = lower(new.email), updated_at = now() where id = new.id;
  perform recalc_profile(new.email);
  return new;
end $$;
revoke all on function public.on_user_email_change() from public, anon, authenticated;

drop trigger if exists on_auth_user_email_changed on auth.users;
create trigger on_auth_user_email_changed after update of email on auth.users
  for each row when (old.email is distinct from new.email) execute function public.on_user_email_change();

-- ---------------------------------------------------------------- 4. a refund is final
create or replace function public.keep_refund()
returns trigger language plpgsql set search_path = public as $$
begin
  if old.status = 'refunded' and new.status <> 'refunded' then
    new.status := 'refunded';
  end if;
  return new;
end $$;
revoke all on function public.keep_refund() from public, anon, authenticated;

drop trigger if exists orders_keep_refund on public.orders;
create trigger orders_keep_refund before update on public.orders
  for each row execute function public.keep_refund();
