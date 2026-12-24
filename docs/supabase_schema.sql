-- semcache isolated schema for Supabase Postgres
-- Uses SECURITY INVOKER functions and strict workspace-scoped RLS policies.
-- pgvector is expected in the extensions schema.

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

-- 1. Visitor workspace registry
CREATE TABLE IF NOT EXISTS public.semcache_workspaces (
  id text PRIMARY KEY CHECK (id ~ '^[a-zA-Z0-9_-]{8,64}$'),
  created_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now()
);

-- 2. Per-workspace KB version state (powers instant zero-downtime invalidation)
CREATE TABLE IF NOT EXISTS public.semcache_workspace_state (
  workspace_id text PRIMARY KEY REFERENCES public.semcache_workspaces(id) ON DELETE CASCADE,
  kb_version integer NOT NULL DEFAULT 1 CHECK (kb_version >= 1),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- 3. L1 / L2 cached answers with deterministic hard-slot signatures and pgvector embeddings
CREATE TABLE IF NOT EXISTS public.semcache_entries (
  id text PRIMARY KEY,
  workspace_id text NOT NULL REFERENCES public.semcache_workspaces(id) ON DELETE CASCADE,
  tenant_id text NOT NULL,
  kb_version integer NOT NULL CHECK (kb_version >= 1),
  query_raw text NOT NULL,
  query_norm text NOT NULL,
  query_hash text NOT NULL,
  entity_sig jsonb NOT NULL DEFAULT '[]'::jsonb,
  temporal_sig jsonb NOT NULL DEFAULT '[]'::jsonb,
  action_sig text NOT NULL DEFAULT 'general:pos',
  response_text text NOT NULL,
  model_id text NOT NULL,
  embedding extensions.vector(384) NOT NULL,
  is_seeded boolean NOT NULL DEFAULT false,
  hit_count integer NOT NULL DEFAULT 0 CHECK (hit_count >= 0),
  ttl_expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_semcache_entries_exact
  ON public.semcache_entries (workspace_id, tenant_id, kb_version, query_hash);

CREATE INDEX IF NOT EXISTS idx_semcache_entries_ws_ttl
  ON public.semcache_entries (workspace_id, ttl_expires_at);

CREATE INDEX IF NOT EXISTS idx_semcache_entries_hnsw
  ON public.semcache_entries
  USING hnsw (embedding extensions.vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);

-- 4. L3 embedding cache (model_id + normalized text SHA-256 -> vector)
CREATE TABLE IF NOT EXISTS public.semcache_embeddings (
  workspace_id text NOT NULL REFERENCES public.semcache_workspaces(id) ON DELETE CASCADE,
  model_id text NOT NULL,
  text_hash text NOT NULL,
  embedding extensions.vector(384) NOT NULL,
  hit_count integer NOT NULL DEFAULT 0 CHECK (hit_count >= 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, model_id, text_hash)
);

-- 5. Persisted cosine threshold sweep replay runs
CREATE TABLE IF NOT EXISTS public.semcache_replay_runs (
  run_id text PRIMARY KEY,
  workspace_id text NOT NULL REFERENCES public.semcache_workspaces(id) ON DELETE CASCADE,
  mode text NOT NULL,
  threshold numeric(4, 2) NOT NULL,
  total_queries integer NOT NULL DEFAULT 0,
  exact_hits integer NOT NULL DEFAULT 0,
  semantic_true_hits integer NOT NULL DEFAULT 0,
  poison_hits integer NOT NULL DEFAULT 0,
  misses integer NOT NULL DEFAULT 0,
  savings_usd_100k numeric(12, 2) NOT NULL DEFAULT 0,
  p50_ms numeric(10, 2) NOT NULL DEFAULT 0,
  p95_ms numeric(10, 2) NOT NULL DEFAULT 0,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_semcache_runs_ws_created
  ON public.semcache_replay_runs (workspace_id, created_at DESC);

-- 6. Atomic rate limiting buckets for state-changing endpoints
CREATE TABLE IF NOT EXISTS public.semcache_rate_limits (
  bucket_key text PRIMARY KEY,
  request_count integer NOT NULL DEFAULT 0,
  window_reset_at timestamptz NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- Enable Row-Level Security on every semcache table
ALTER TABLE public.semcache_workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.semcache_workspace_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.semcache_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.semcache_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.semcache_replay_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.semcache_rate_limits ENABLE ROW LEVEL SECURITY;

-- Policies (workspace_id bound via app.workspace_id transaction setting)
CREATE POLICY semcache_workspaces_self ON public.semcache_workspaces
  FOR ALL TO anon, authenticated
  USING (id = nullif(current_setting('app.workspace_id', true), ''))
  WITH CHECK (id = nullif(current_setting('app.workspace_id', true), ''));

CREATE POLICY semcache_state_self ON public.semcache_workspace_state
  FOR ALL TO anon, authenticated
  USING (workspace_id = nullif(current_setting('app.workspace_id', true), ''))
  WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), ''));

CREATE POLICY semcache_entries_self ON public.semcache_entries
  FOR ALL TO anon, authenticated
  USING (workspace_id = nullif(current_setting('app.workspace_id', true), ''))
  WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), ''));

CREATE POLICY semcache_embeddings_self ON public.semcache_embeddings
  FOR ALL TO anon, authenticated
  USING (workspace_id = nullif(current_setting('app.workspace_id', true), ''))
  WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), ''));

CREATE POLICY semcache_runs_self ON public.semcache_replay_runs
  FOR ALL TO anon, authenticated
  USING (workspace_id = nullif(current_setting('app.workspace_id', true), ''))
  WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), ''));

CREATE POLICY semcache_rate_limits_self ON public.semcache_rate_limits
  FOR ALL TO anon, authenticated
  USING (bucket_key = nullif(current_setting('app.rate_bucket', true), ''))
  WITH CHECK (bucket_key = nullif(current_setting('app.rate_bucket', true), ''));

-- Explicit grants for PostgREST roles (enforced by RLS above)
GRANT SELECT, INSERT, UPDATE ON public.semcache_workspaces TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.semcache_workspace_state TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.semcache_entries TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.semcache_embeddings TO anon, authenticated;
GRANT SELECT, INSERT, DELETE ON public.semcache_replay_runs TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.semcache_rate_limits TO anon, authenticated;

-- RPC 1: Ensure workspace exists and return current kb_version
CREATE OR REPLACE FUNCTION public.semcache_ensure_workspace(p_workspace_id text)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_kb integer;
BEGIN
  IF p_workspace_id IS NULL OR p_workspace_id !~ '^[a-zA-Z0-9_-]{8,64}$' THEN
    RAISE EXCEPTION 'invalid_workspace_id';
  END IF;

  PERFORM set_config('app.workspace_id', p_workspace_id, true);

  INSERT INTO public.semcache_workspaces (id, last_seen_at)
  VALUES (p_workspace_id, now())
  ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

  INSERT INTO public.semcache_workspace_state (workspace_id, kb_version, updated_at)
  VALUES (p_workspace_id, 1, now())
  ON CONFLICT (workspace_id) DO NOTHING;

  SELECT kb_version INTO v_kb
  FROM public.semcache_workspace_state
  WHERE workspace_id = p_workspace_id;

  RETURN coalesce(v_kb, 1);
END;
$$;

-- RPC 2: Bump workspace kb_version for instant zero-downtime invalidation
CREATE OR REPLACE FUNCTION public.semcache_bump_kb_version(p_workspace_id text)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_kb integer;
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  INSERT INTO public.semcache_workspaces (id, last_seen_at)
  VALUES (p_workspace_id, now())
  ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

  INSERT INTO public.semcache_workspace_state (workspace_id, kb_version, updated_at)
  VALUES (p_workspace_id, 2, now())
  ON CONFLICT (workspace_id) DO UPDATE
    SET kb_version = public.semcache_workspace_state.kb_version + 1,
        updated_at = now()
  RETURNING kb_version INTO v_kb;

  RETURN v_kb;
END;
$$;

-- RPC 3: List all entries in a workspace
CREATE OR REPLACE FUNCTION public.semcache_list_entries(
  p_workspace_id text,
  p_tenant_id text DEFAULT NULL,
  p_kb_version integer DEFAULT NULL
)
RETURNS TABLE (
  id text,
  tenant_id text,
  kb_version integer,
  query_raw text,
  query_norm text,
  query_hash text,
  entity_sig jsonb,
  temporal_sig jsonb,
  action_sig text,
  response_text text,
  model_id text,
  is_seeded boolean,
  hit_count integer,
  ttl_expires_at timestamptz,
  created_at timestamptz
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  RETURN QUERY
  SELECT
    e.id, e.tenant_id, e.kb_version, e.query_raw, e.query_norm, e.query_hash,
    e.entity_sig, e.temporal_sig, e.action_sig, e.response_text, e.model_id,
    e.is_seeded, e.hit_count, e.ttl_expires_at, e.created_at
  FROM public.semcache_entries e
  WHERE e.workspace_id = p_workspace_id
    AND (p_tenant_id IS NULL OR e.tenant_id = p_tenant_id)
    AND (p_kb_version IS NULL OR e.kb_version = p_kb_version)
  ORDER BY e.is_seeded DESC, e.created_at DESC;
END;
$$;

-- RPC 4: Upsert a cached entry (including pgvector embedding)
CREATE OR REPLACE FUNCTION public.semcache_upsert_entry(
  p_workspace_id text,
  p_id text,
  p_tenant_id text,
  p_kb_version integer,
  p_query_raw text,
  p_query_norm text,
  p_query_hash text,
  p_entity_sig jsonb,
  p_temporal_sig jsonb,
  p_action_sig text,
  p_response_text text,
  p_model_id text,
  p_embedding text,
  p_is_seeded boolean,
  p_ttl_expires_at timestamptz
)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  INSERT INTO public.semcache_workspaces (id, last_seen_at)
  VALUES (p_workspace_id, now())
  ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

  INSERT INTO public.semcache_entries (
    id, workspace_id, tenant_id, kb_version, query_raw, query_norm, query_hash,
    entity_sig, temporal_sig, action_sig, response_text, model_id,
    embedding, is_seeded, ttl_expires_at
  ) VALUES (
    p_id, p_workspace_id, p_tenant_id, p_kb_version, p_query_raw, p_query_norm, p_query_hash,
    coalesce(p_entity_sig, '[]'::jsonb), coalesce(p_temporal_sig, '[]'::jsonb),
    p_action_sig, p_response_text, p_model_id,
    p_embedding::extensions.vector(384), coalesce(p_is_seeded, false), p_ttl_expires_at
  )
  ON CONFLICT (id) DO UPDATE SET
    query_raw = EXCLUDED.query_raw,
    query_norm = EXCLUDED.query_norm,
    query_hash = EXCLUDED.query_hash,
    entity_sig = EXCLUDED.entity_sig,
    temporal_sig = EXCLUDED.temporal_sig,
    action_sig = EXCLUDED.action_sig,
    response_text = EXCLUDED.response_text,
    model_id = EXCLUDED.model_id,
    embedding = EXCLUDED.embedding,
    ttl_expires_at = EXCLUDED.ttl_expires_at;
END;
$$;

-- RPC 5: Delete a single entry inside a workspace
CREATE OR REPLACE FUNCTION public.semcache_delete_entry(
  p_workspace_id text,
  p_entry_id text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_count integer;
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);
  DELETE FROM public.semcache_entries
  WHERE workspace_id = p_workspace_id AND id = p_entry_id;
  GET DIAGNOSTICS v_count = ROW_COUNT;
  RETURN v_count;
END;
$$;

-- RPC 6: L1 exact lookup
CREATE OR REPLACE FUNCTION public.semcache_exact_lookup(
  p_workspace_id text,
  p_tenant_id text,
  p_kb_version integer,
  p_query_hash text
)
RETURNS TABLE (
  id text,
  tenant_id text,
  kb_version integer,
  query_raw text,
  query_norm text,
  query_hash text,
  entity_sig jsonb,
  temporal_sig jsonb,
  action_sig text,
  response_text text,
  model_id text,
  is_seeded boolean,
  hit_count integer,
  ttl_expires_at timestamptz,
  created_at timestamptz
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  UPDATE public.semcache_entries e
  SET hit_count = e.hit_count + 1
  WHERE e.workspace_id = p_workspace_id
    AND e.tenant_id = p_tenant_id
    AND e.kb_version = p_kb_version
    AND e.query_hash = p_query_hash
    AND e.ttl_expires_at > now();

  RETURN QUERY
  SELECT
    e.id, e.tenant_id, e.kb_version, e.query_raw, e.query_norm, e.query_hash,
    e.entity_sig, e.temporal_sig, e.action_sig, e.response_text, e.model_id,
    e.is_seeded, e.hit_count, e.ttl_expires_at, e.created_at
  FROM public.semcache_entries e
  WHERE e.workspace_id = p_workspace_id
    AND e.tenant_id = p_tenant_id
    AND e.kb_version = p_kb_version
    AND e.query_hash = p_query_hash
    AND e.ttl_expires_at > now()
  ORDER BY e.created_at DESC
  LIMIT 1;
END;
$$;

-- RPC 7: L2 vector similarity search using pgvector cosine distance
CREATE OR REPLACE FUNCTION public.semcache_search_semantic(
  p_workspace_id text,
  p_query_vec text,
  p_limit integer DEFAULT 12
)
RETURNS TABLE (
  id text,
  tenant_id text,
  kb_version integer,
  query_raw text,
  query_norm text,
  query_hash text,
  entity_sig jsonb,
  temporal_sig jsonb,
  action_sig text,
  response_text text,
  model_id text,
  is_seeded boolean,
  hit_count integer,
  ttl_expires_at timestamptz,
  created_at timestamptz,
  cosine_similarity double precision
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_vec extensions.vector(384);
  v_lim integer := greatest(1, least(coalesce(p_limit, 12), 50));
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);
  v_vec := p_query_vec::extensions.vector(384);

  RETURN QUERY
  SELECT
    e.id, e.tenant_id, e.kb_version, e.query_raw, e.query_norm, e.query_hash,
    e.entity_sig, e.temporal_sig, e.action_sig, e.response_text, e.model_id,
    e.is_seeded, e.hit_count, e.ttl_expires_at, e.created_at,
    (1.0 - (e.embedding <=> v_vec))::double precision AS cosine_similarity
  FROM public.semcache_entries e
  WHERE e.workspace_id = p_workspace_id
  ORDER BY e.embedding <=> v_vec ASC
  LIMIT v_lim;
END;
$$;

-- RPC 8: L3 embedding cache lookup + write
CREATE OR REPLACE FUNCTION public.semcache_get_embedding(
  p_workspace_id text,
  p_model_id text,
  p_text_hash text
)
RETURNS text
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_emb text;
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  UPDATE public.semcache_embeddings
  SET hit_count = hit_count + 1
  WHERE workspace_id = p_workspace_id
    AND model_id = p_model_id
    AND text_hash = p_text_hash
  RETURNING embedding::text INTO v_emb;

  RETURN v_emb;
END;
$$;

CREATE OR REPLACE FUNCTION public.semcache_put_embedding(
  p_workspace_id text,
  p_model_id text,
  p_text_hash text,
  p_embedding text
)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  INSERT INTO public.semcache_workspaces (id, last_seen_at)
  VALUES (p_workspace_id, now())
  ON CONFLICT (id) DO UPDATE SET last_seen_at = now();

  INSERT INTO public.semcache_embeddings (workspace_id, model_id, text_hash, embedding)
  VALUES (p_workspace_id, p_model_id, p_text_hash, p_embedding::extensions.vector(384))
  ON CONFLICT (workspace_id, model_id, text_hash) DO NOTHING;
END;
$$;

CREATE OR REPLACE FUNCTION public.semcache_count_embeddings(p_workspace_id text)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_count integer;
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);
  SELECT count(*)::integer INTO v_count
  FROM public.semcache_embeddings
  WHERE workspace_id = p_workspace_id;
  RETURN coalesce(v_count, 0);
END;
$$;

-- RPC 9: Increment hit count on semantic hit
CREATE OR REPLACE FUNCTION public.semcache_increment_hit(
  p_workspace_id text,
  p_entry_id text
)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);
  UPDATE public.semcache_entries
  SET hit_count = hit_count + 1
  WHERE workspace_id = p_workspace_id AND id = p_entry_id;
END;
$$;

-- RPC 10: Replay runs persistence
CREATE OR REPLACE FUNCTION public.semcache_save_run(
  p_workspace_id text,
  p_run_id text,
  p_mode text,
  p_threshold numeric,
  p_total_queries integer,
  p_exact_hits integer,
  p_semantic_true_hits integer,
  p_poison_hits integer,
  p_misses integer,
  p_savings_usd_100k numeric,
  p_p50_ms numeric,
  p_p95_ms numeric,
  p_details jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  INSERT INTO public.semcache_replay_runs (
    run_id, workspace_id, mode, threshold, total_queries,
    exact_hits, semantic_true_hits, poison_hits, misses,
    savings_usd_100k, p50_ms, p95_ms, details
  ) VALUES (
    p_run_id, p_workspace_id, p_mode, p_threshold, p_total_queries,
    p_exact_hits, p_semantic_true_hits, p_poison_hits, p_misses,
    p_savings_usd_100k, p_p50_ms, p_p95_ms, coalesce(p_details, '{}'::jsonb)
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.semcache_list_runs(
  p_workspace_id text,
  p_limit integer DEFAULT 20
)
RETURNS TABLE (
  run_id text,
  mode text,
  threshold numeric,
  total_queries integer,
  exact_hits integer,
  semantic_true_hits integer,
  poison_hits integer,
  misses integer,
  savings_usd_100k numeric,
  p50_ms numeric,
  p95_ms numeric,
  details jsonb,
  created_at timestamptz
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_lim integer := greatest(1, least(coalesce(p_limit, 20), 50));
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);

  RETURN QUERY
  SELECT
    r.run_id, r.mode, r.threshold, r.total_queries,
    r.exact_hits, r.semantic_true_hits, r.poison_hits, r.misses,
    r.savings_usd_100k, r.p50_ms, r.p95_ms, r.details, r.created_at
  FROM public.semcache_replay_runs r
  WHERE r.workspace_id = p_workspace_id
  ORDER BY r.created_at DESC
  LIMIT v_lim;
END;
$$;

CREATE OR REPLACE FUNCTION public.semcache_delete_run(
  p_workspace_id text,
  p_run_id text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_count integer;
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);
  DELETE FROM public.semcache_replay_runs
  WHERE workspace_id = p_workspace_id AND run_id = p_run_id;
  GET DIAGNOSTICS v_count = ROW_COUNT;
  RETURN v_count;
END;
$$;

-- RPC 11: Reset workspace back to empty v1 before re-seeding
CREATE OR REPLACE FUNCTION public.semcache_reset_workspace(p_workspace_id text)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
BEGIN
  PERFORM set_config('app.workspace_id', coalesce(p_workspace_id, ''), true);
  DELETE FROM public.semcache_entries WHERE workspace_id = p_workspace_id;
  DELETE FROM public.semcache_embeddings WHERE workspace_id = p_workspace_id;
  DELETE FROM public.semcache_replay_runs WHERE workspace_id = p_workspace_id;
  INSERT INTO public.semcache_workspace_state (workspace_id, kb_version, updated_at)
  VALUES (p_workspace_id, 1, now())
  ON CONFLICT (workspace_id) DO UPDATE
    SET kb_version = 1, updated_at = now();
END;
$$;

-- RPC 12: Atomic sliding-window rate limit check
CREATE OR REPLACE FUNCTION public.semcache_consume_rate_limit(
  p_bucket_key text,
  p_limit integer,
  p_window_seconds integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  v_count integer;
BEGIN
  IF p_bucket_key IS NULL OR length(p_bucket_key) < 4 THEN
    RETURN false;
  END IF;

  PERFORM set_config('app.rate_bucket', p_bucket_key, true);

  INSERT INTO public.semcache_rate_limits (bucket_key, request_count, window_reset_at, updated_at)
  VALUES (
    p_bucket_key,
    1,
    now() + make_interval(secs => greatest(1, p_window_seconds)),
    now()
  )
  ON CONFLICT (bucket_key) DO UPDATE SET
    request_count = CASE
      WHEN public.semcache_rate_limits.window_reset_at <= now() THEN 1
      ELSE public.semcache_rate_limits.request_count + 1
    END,
    window_reset_at = CASE
      WHEN public.semcache_rate_limits.window_reset_at <= now()
        THEN now() + make_interval(secs => greatest(1, p_window_seconds))
      ELSE public.semcache_rate_limits.window_reset_at
    END,
    updated_at = now()
  RETURNING request_count INTO v_count;

  RETURN v_count <= greatest(1, p_limit);
END;
$$;
