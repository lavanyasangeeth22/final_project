-- RetailPulse Phase 2 M3 — additive hosted worker/job columns
-- Apply after 0001_phase2_schema.sql via Supabase SQL Editor (or `supabase db push`).
-- Keeps 0001 immutable so projects that already ran it can upgrade in place.

alter table public.jobs
  add column if not exists error_stage text,
  add column if not exists result_json jsonb not null default '{}'::jsonb,
  add column if not exists updated_at timestamptz not null default now();

-- One active (queued/running/cancelling) job per workspace. The API enforces this in
-- code; the partial unique index is a last line of defence against double dispatch.
create unique index if not exists idx_jobs_one_active_per_workspace
  on public.jobs(workspace_id)
  where state in ('queued', 'running', 'cancelling');

create index if not exists idx_jobs_state_updated
  on public.jobs(state, updated_at);

-- Keep updated_at fresh when the worker / API patches rows.
create or replace function public.rp_touch_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists trg_jobs_touch_updated_at on public.jobs;
create trigger trg_jobs_touch_updated_at
  before update on public.jobs
  for each row execute function public.rp_touch_updated_at();

drop trigger if exists trg_workspaces_touch_updated_at on public.workspaces;
create trigger trg_workspaces_touch_updated_at
  before update on public.workspaces
  for each row execute function public.rp_touch_updated_at();

-- Jobs are written by the service-role API and worker (which bypass RLS); members
-- already have select-only access from 0001. Explicit grants kept minimal.
grant select on public.jobs to authenticated;
grant select on public.workspace_versions to authenticated;

-- Verify after applying:
--   select column_name from information_schema.columns where table_name = 'jobs';
--   select indexname from pg_indexes where tablename = 'jobs';
