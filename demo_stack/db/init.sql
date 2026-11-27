create table if not exists orders   (id bigserial primary key, amount_cents int not null, created_at timestamptz default now());
create table if not exists payments (id bigserial primary key, order_id bigint not null, amount_cents int not null, created_at timestamptz default now());
-- Application role: NOT a superuser, so it cannot take the reserved slots kept for the monitor.
do $$ begin
  if not exists (select from pg_roles where rolname = 'app') then
    create role app login password 'app';
  end if;
end $$;
grant select, insert on orders, payments to app;
grant usage on all sequences in schema public to app;

-- read-only monitor role for the control plane (pg_stat_activity per application_name)
do $$ begin
  if not exists (select from pg_roles where rolname = 'monitor') then
    create role monitor login password 'monitor';
    grant pg_monitor to monitor;
  end if;
end $$;
-- lets the monitor still connect (and report) when application connections are exhausted
grant pg_use_reserved_connections to monitor;
