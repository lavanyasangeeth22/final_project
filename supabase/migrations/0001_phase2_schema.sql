-- RetailPulse Phase 2 — Initial Supabase Postgres schema + Row Level Security (RLS)
-- Target: Supabase Free Tier (Postgres 15+, Auth enabled, Storage enabled)
-- Apply via: Supabase Dashboard -> SQL Editor (or `supabase db push` via Supabase CLI).

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Organisations, memberships & invitations
-- ---------------------------------------------------------------------------
create table if not exists public.organisations (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(trim(name)) between 1 and 120),
  slug text not null unique check (slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'),
  branding_json jsonb not null default '{}'::jsonb,
  created_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.memberships (
  org_id uuid not null references public.organisations(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null check (role in ('owner', 'admin', 'editor', 'viewer')),
  invited_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  primary key (org_id, user_id)
);

create table if not exists public.invitations (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references public.organisations(id) on delete cascade,
  email text not null,
  role text not null check (role in ('admin', 'editor', 'viewer')),
  token_hash text not null unique,
  expires_at timestamptz not null,
  accepted_at timestamptz,
  created_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 2. Workspaces, immutable versions & durable jobs
-- ---------------------------------------------------------------------------
create table if not exists public.workspaces (
  id text primary key check (id ~ '^ws_[a-f0-9]{10}$'),
  org_id uuid not null references public.organisations(id) on delete cascade,
  name text not null check (char_length(trim(name)) between 1 and 120),
  kind text not null check (kind in ('uploaded', 'sample', 'connector')),
  state text not null default 'draft' check (
    state in ('draft', 'queued', 'running', 'ready', 'ready_with_warnings', 'failed')
  ),
  active_version_id uuid,
  config_json jsonb not null default '{}'::jsonb,
  trained_config_json jsonb not null default '{}'::jsonb,
  mapping_json jsonb not null default '{}'::jsonb,
  source_json jsonb not null default '{}'::jsonb,
  created_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz
);

create table if not exists public.workspace_versions (
  id uuid primary key default gen_random_uuid(),
  workspace_id text not null references public.workspaces(id) on delete cascade,
  version_tag text not null check (version_tag ~ '^v[0-9]+$'),
  storage_prefix text not null,
  manifest_json jsonb not null default '{}'::jsonb,
  counts_json jsonb not null default '{}'::jsonb,
  windows_json jsonb not null default '{}'::jsonb,
  quality_json jsonb not null default '{}'::jsonb,
  categories_json jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now(),
  unique (workspace_id, version_tag)
);

alter table public.workspaces
  drop constraint if exists workspaces_active_version_fk;
alter table public.workspaces
  add constraint workspaces_active_version_fk
  foreign key (active_version_id) references public.workspace_versions(id) on delete set null;

create table if not exists public.jobs (
  id text primary key,
  workspace_id text not null references public.workspaces(id) on delete cascade,
  kind text not null default 'pipeline' check (kind in ('pipeline', 'connector_sync')),
  version_tag text,
  state text not null default 'queued' check (
    state in ('queued', 'running', 'cancelling', 'cancelled', 'succeeded', 'failed')
  ),
  stage text not null default 'queued',
  progress_pct int not null default 0 check (progress_pct between 0 and 100),
  message text,
  error_message text,
  github_run_id text,
  attempts int not null default 0,
  max_attempts int not null default 2,
  created_by uuid references auth.users(id) on delete set null,
  queued_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);

-- ---------------------------------------------------------------------------
-- 3. Share links, connectors, AI config/usage & audit log
-- ---------------------------------------------------------------------------
create table if not exists public.share_links (
  id uuid primary key default gen_random_uuid(),
  workspace_id text not null references public.workspaces(id) on delete cascade,
  version_id uuid references public.workspace_versions(id) on delete set null,
  token_hash text not null unique,
  label text,
  passcode_hash text,
  allow_customer_data boolean not null default false,
  allow_ai boolean not null default false,
  expires_at timestamptz,
  revoked_at timestamptz,
  access_count bigint not null default 0,
  last_accessed_at timestamptz,
  created_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now()
);

create table if not exists public.connectors (
  id uuid primary key default gen_random_uuid(),
  workspace_id text not null references public.workspaces(id) on delete cascade,
  type text not null check (type in ('s3_csv', 'shopify', 'woocommerce', 'stripe', 'amazon')),
  status text not null default 'paused' check (status in ('active', 'paused', 'error')),
  encrypted_credentials text not null,
  config_json jsonb not null default '{}'::jsonb,
  mapping_json jsonb not null default '{}'::jsonb,
  schedule_cron text,
  last_cursor text,
  last_sync_at timestamptz,
  next_run_at timestamptz,
  consecutive_failures int not null default 0,
  created_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now()
);

create table if not exists public.connector_runs (
  id uuid primary key default gen_random_uuid(),
  connector_id uuid not null references public.connectors(id) on delete cascade,
  job_id text references public.jobs(id) on delete set null,
  state text not null check (state in ('queued', 'running', 'succeeded', 'failed')),
  rows_fetched int not null default 0,
  rows_new int not null default 0,
  error_summary text,
  started_at timestamptz not null default now(),
  finished_at timestamptz
);

create table if not exists public.workspace_ai_configs (
  workspace_id text primary key references public.workspaces(id) on delete cascade,
  provider text not null default 'auto',
  model text,
  base_url text,
  encrypted_api_key text,
  monthly_token_cap bigint,
  enabled boolean not null default true,
  updated_by uuid references auth.users(id) on delete set null,
  updated_at timestamptz not null default now()
);

create table if not exists public.ai_usage_ledger (
  id bigserial primary key,
  org_id uuid not null references public.organisations(id) on delete cascade,
  workspace_id text references public.workspaces(id) on delete set null,
  user_id uuid references auth.users(id) on delete set null,
  input_tokens int not null default 0,
  output_tokens int not null default 0,
  estimated_cost_usd numeric(10, 6) not null default 0,
  status text not null default 'ok',
  created_at timestamptz not null default now()
);

create table if not exists public.audit_events (
  id bigserial primary key,
  org_id uuid references public.organisations(id) on delete cascade,
  actor_user_id uuid references auth.users(id) on delete set null,
  action text not null,
  target_type text,
  target_id text,
  metadata_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- Indexes
create index if not exists idx_workspaces_org on public.workspaces(org_id) where deleted_at is null;
create index if not exists idx_jobs_workspace_queued on public.jobs(workspace_id, queued_at desc);
create index if not exists idx_versions_workspace on public.workspace_versions(workspace_id, created_at desc);
create index if not exists idx_share_links_ws on public.share_links(workspace_id) where revoked_at is null;
create index if not exists idx_ai_usage_org_month on public.ai_usage_ledger(org_id, created_at desc);
create index if not exists idx_audit_org_time on public.audit_events(org_id, created_at desc);

-- ---------------------------------------------------------------------------
-- 4. RLS helper functions & strict tenant isolation policies
-- ---------------------------------------------------------------------------
create or replace function public.rp_org_role(p_org_id uuid)
returns text
language sql
stable
security definer
set search_path = public
as $$
  select role
  from public.memberships
  where org_id = p_org_id and user_id = auth.uid()
  limit 1;
$$;

create or replace function public.rp_is_org_member(p_org_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.memberships
    where org_id = p_org_id and user_id = auth.uid()
  );
$$;

create or replace function public.rp_workspace_org(p_ws_id text)
returns uuid
language sql
stable
security definer
set search_path = public
as $$
  select org_id from public.workspaces
  where id = p_ws_id and deleted_at is null
  limit 1;
$$;

alter table public.organisations enable row level security;
alter table public.memberships enable row level security;
alter table public.invitations enable row level security;
alter table public.workspaces enable row level security;
alter table public.workspace_versions enable row level security;
alter table public.jobs enable row level security;
alter table public.share_links enable row level security;
alter table public.connectors enable row level security;
alter table public.connector_runs enable row level security;
alter table public.workspace_ai_configs enable row level security;
alter table public.ai_usage_ledger enable row level security;
alter table public.audit_events enable row level security;

-- Organisations: members can read; owners/admins can update; authenticated users can create.
drop policy if exists orgs_select on public.organisations;
create policy orgs_select on public.organisations for select
  using (public.rp_is_org_member(id));
drop policy if exists orgs_insert on public.organisations;
create policy orgs_insert on public.organisations for insert
  with check (auth.uid() is not null);
drop policy if exists orgs_update on public.organisations;
create policy orgs_update on public.organisations for update
  using (public.rp_org_role(id) in ('owner', 'admin'));
drop policy if exists orgs_delete on public.organisations;
create policy orgs_delete on public.organisations for delete
  using (public.rp_org_role(id) = 'owner');

-- Memberships: members can read; owners/admins manage; bootstrap allows creator to become owner.
drop policy if exists memberships_select on public.memberships;
create policy memberships_select on public.memberships for select
  using (public.rp_is_org_member(org_id));
drop policy if exists memberships_manage on public.memberships;
create policy memberships_manage on public.memberships for all
  using (public.rp_org_role(org_id) in ('owner', 'admin'))
  with check (public.rp_org_role(org_id) in ('owner', 'admin'));

-- Invitations: admins/owners only.
drop policy if exists invites_admin on public.invitations;
create policy invites_admin on public.invitations for all
  using (public.rp_org_role(org_id) in ('owner', 'admin'))
  with check (public.rp_org_role(org_id) in ('owner', 'admin'));

-- Workspaces: members read; editors+ create/update; owners delete.
drop policy if exists ws_select on public.workspaces;
create policy ws_select on public.workspaces for select
  using (public.rp_is_org_member(org_id) and deleted_at is null);
drop policy if exists ws_insert on public.workspaces;
create policy ws_insert on public.workspaces for insert
  with check (public.rp_org_role(org_id) in ('owner', 'admin', 'editor'));
drop policy if exists ws_update on public.workspaces;
create policy ws_update on public.workspaces for update
  using (public.rp_org_role(org_id) in ('owner', 'admin', 'editor'));
drop policy if exists ws_delete on public.workspaces;
create policy ws_delete on public.workspaces for delete
  using (public.rp_org_role(org_id) = 'owner');

-- Versions & Jobs: members read; writes done by service role / editors+.
drop policy if exists versions_select on public.workspace_versions;
create policy versions_select on public.workspace_versions for select
  using (public.rp_is_org_member(public.rp_workspace_org(workspace_id)));

drop policy if exists jobs_select on public.jobs;
create policy jobs_select on public.jobs for select
  using (public.rp_is_org_member(public.rp_workspace_org(workspace_id)));

-- Share links, connectors, AI config: admins/owners only (secrets never readable by viewers/editors).
drop policy if exists shares_admin on public.share_links;
create policy shares_admin on public.share_links for all
  using (public.rp_org_role(public.rp_workspace_org(workspace_id)) in ('owner', 'admin'))
  with check (public.rp_org_role(public.rp_workspace_org(workspace_id)) in ('owner', 'admin'));

drop policy if exists connectors_admin on public.connectors;
create policy connectors_admin on public.connectors for all
  using (public.rp_org_role(public.rp_workspace_org(workspace_id)) in ('owner', 'admin'))
  with check (public.rp_org_role(public.rp_workspace_org(workspace_id)) in ('owner', 'admin'));

drop policy if exists connector_runs_select on public.connector_runs;
create policy connector_runs_select on public.connector_runs for select
  using (
    exists (
      select 1 from public.connectors c
      where c.id = connector_id
        and public.rp_is_org_member(public.rp_workspace_org(c.workspace_id))
    )
  );

drop policy if exists ai_cfg_admin on public.workspace_ai_configs;
create policy ai_cfg_admin on public.workspace_ai_configs for all
  using (public.rp_org_role(public.rp_workspace_org(workspace_id)) in ('owner', 'admin'))
  with check (public.rp_org_role(public.rp_workspace_org(workspace_id)) in ('owner', 'admin'));

drop policy if exists ai_usage_select on public.ai_usage_ledger;
create policy ai_usage_select on public.ai_usage_ledger for select
  using (public.rp_is_org_member(org_id));

drop policy if exists audit_admin on public.audit_events;
create policy audit_admin on public.audit_events for select
  using (public.rp_org_role(org_id) in ('owner', 'admin'));

-- ---------------------------------------------------------------------------
-- 5. Storage buckets (Supabase Free: 1 GB total, 50 MB max per file)
-- ---------------------------------------------------------------------------
insert into storage.buckets (id, name, public, file_size_limit)
values
  ('retailpulse-uploads', 'retailpulse-uploads', false, 52428800),
  ('retailpulse-artifacts', 'retailpulse-artifacts', false, 52428800),
  ('retailpulse-branding', 'retailpulse-branding', true, 1048576)
on conflict (id) do nothing;
