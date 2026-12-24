import type {
  CacheEntryItem,
  CustomSweepQuery,
  LookupResponse,
  PrefixAuditResponse,
  PrefixPresetItem,
  PromptBlock,
  SavedRunItem,
  ScenarioItem,
  SweepResponse,
  WorkspaceStateResponse,
} from "./types";

const WORKSPACE_STORAGE_KEY = "semcache_workspace_id";

export function getOrCreateWorkspaceId(): string {
  if (typeof window === "undefined") {
    return "ws_default_local";
  }
  const existing = window.localStorage.getItem(WORKSPACE_STORAGE_KEY);
  if (existing && /^[a-zA-Z0-9_-]{8,64}$/.test(existing)) {
    return existing;
  }
  const rand = Math.random().toString(36).slice(2, 12);
  const generated = `ws_${rand}_${Date.now().toString(36).slice(-4)}`;
  window.localStorage.setItem(WORKSPACE_STORAGE_KEY, generated);
  return generated;
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const wsId = getOrCreateWorkspaceId();
  const headers = new Headers(init?.headers);
  headers.set("X-Workspace-Id", wsId);
  if (init?.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, {
    ...init,
    headers,
    cache: "no-store",
  });

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data?.detail) {
        message = data.detail;
      }
    } catch {
      // keep fallback message
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export function fetchState(): Promise<WorkspaceStateResponse> {
  return apiRequest<WorkspaceStateResponse>("/api/state");
}

export function fetchScenarios(): Promise<ScenarioItem[]> {
  return apiRequest<ScenarioItem[]>("/api/scenarios");
}

export function fetchEntries(tenantId?: string): Promise<CacheEntryItem[]> {
  const q = tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : "";
  return apiRequest<CacheEntryItem[]>(`/api/entries${q}`);
}

export function createEntry(payload: {
  tenant_id: string;
  query: string;
  response: string;
  ttl_seconds: number;
}): Promise<CacheEntryItem> {
  return apiRequest<CacheEntryItem>("/api/entries", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteEntry(entryId: string): Promise<{ deleted: boolean; id: string }> {
  return apiRequest(`/api/entries/${encodeURIComponent(entryId)}`, {
    method: "DELETE",
  });
}

export function runLookup(payload: {
  query: string;
  tenant_id: string;
  naive_threshold: number;
  guarded_threshold: number;
  preset_id: string;
  prefix_aligned: boolean;
}): Promise<LookupResponse> {
  return apiRequest<LookupResponse>("/api/lookup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function bumpKbVersion(): Promise<{ workspace_id: string; kb_version: number }> {
  return apiRequest("/api/kb/bump", { method: "POST" });
}

export function resetWorkspace(): Promise<{ workspace_id: string; kb_version: number }> {
  return apiRequest("/api/workspace/reset", { method: "POST" });
}

export function runSweep(payload: {
  preset_id: string;
  prefix_aligned: boolean;
  save_run: boolean;
  custom_queries: CustomSweepQuery[];
}): Promise<SweepResponse> {
  return apiRequest<SweepResponse>("/api/sweep", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchRuns(): Promise<SavedRunItem[]> {
  return apiRequest<SavedRunItem[]>("/api/runs");
}

export function deleteRun(runId: string): Promise<{ deleted: boolean; run_id: string }> {
  return apiRequest(`/api/runs/${encodeURIComponent(runId)}`, {
    method: "DELETE",
  });
}

export function fetchPrefixPresets(): Promise<PrefixPresetItem[]> {
  return apiRequest<PrefixPresetItem[]>("/api/prefix/presets");
}

export function auditPrefix(payload: {
  blocks: PromptBlock[];
  preset_id: string;
  requests_per_month: number;
}): Promise<PrefixAuditResponse> {
  return apiRequest<PrefixAuditResponse>("/api/prefix/audit", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
