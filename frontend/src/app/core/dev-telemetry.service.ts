import { Injectable, computed, inject, signal } from '@angular/core';
import { resolveApiUrl } from './api-config';
import { BrandingService } from './branding.service';

export interface ClientApiCallLog {
  id: string;
  method: string;
  url: string;
  status: number | 'PENDING' | 'ERROR';
  clientMs: number | null;
  serverMs: number | null;
  traceId: string;
  serverRuntime: string;
  redisMode: string;
  dbBackend: string;
  startedAt: string;
  pending: boolean;
}

export interface DemoDebugFeed {
  enabled: boolean;
  portal_mode: string;
  demo_debug_enabled: boolean;
  demo_debug_note?: string;
  reason?: string;
  server_time_utc?: string;
  servers: Array<{ name: string; endpoint: string; status: string; detail: string }>;
  mcp_tools: Array<{ tool: string; code: string; purpose: string }>;
  langgraph_pipeline: {
    graph?: string;
    checkpointer?: string;
    nodes: string[];
    latest_execution?: any;
  };
  llm_slm_models: Array<{
    id: number;
    provider: string;
    model_alias: string;
    model_id: string;
    is_enabled: boolean;
    priority_order: number;
    max_tokens: number;
  }>;
  ai_flows: Array<{
    flow_key: string;
    display_name: string;
    engine_type: string;
    model_id: string;
    is_enabled: boolean;
    timeout_ms: number;
  }>;
  recent_executions: Array<{
    id: string;
    timestamp: string;
    category: string;
    title: string;
    method: string;
    path: string;
    status_code: number;
    latency_ms: number;
    actor_role: string;
    trace_id: string;
    code_ref: string;
    layers: string[];
    mcp_tool?: string | null;
    langgraph_node?: string | null;
    ai_engine?: string | null;
    model_used?: string | null;
    token_usage?: any;
    summary?: any;
    snippet?: string;
  }>;
  recent_audit_events: Array<{
    id: number;
    entity_type: string;
    step_name: string;
    actor_type: string;
    model_used?: string | null;
    latency_ms?: number | null;
    token_usage?: any;
    status: string;
    trace_id?: string | null;
    created_at: string;
    payload_masked?: any;
  }>;
  observability?: {
    otel_mode: string;
    recent_spans_count: number;
    recent_spans: any[];
    langsmith_mode: string;
    langfuse_mode: string;
  };
}

const HIDE_STORAGE_KEY = 'otr_demo_debug_split_hidden';

@Injectable({ providedIn: 'root' })
export class DevTelemetryService {
  private brandingSvc = inject(BrandingService);

  readonly hiddenByUser = signal<boolean>(this.readInitialHidden());
  readonly clientCalls = signal<ClientApiCallLog[]>([]);
  readonly feed = signal<DemoDebugFeed | null>(null);
  readonly loadingFeed = signal(false);
  readonly lastFeedError = signal('');

  readonly inFlightCount = computed(() => this.clientCalls().filter((c) => c.pending).length);
  readonly lastCompletedCall = computed(() => this.clientCalls().find((c) => !c.pending) ?? null);

  private refreshTimer: ReturnType<typeof setTimeout> | null = null;
  private callCounter = 0;

  private readInitialHidden(): boolean {
    try {
      return localStorage.getItem(HIDE_STORAGE_KEY) === '1';
    } catch {
      return false;
    }
  }

  setHidden(hidden: boolean): void {
    this.hiddenByUser.set(hidden);
    try {
      localStorage.setItem(HIDE_STORAGE_KEY, hidden ? '1' : '0');
    } catch {
      // Ignore storage quota / privacy mode issues
    }
    if (!hidden && this.brandingSvc.isDemoDebugActive()) {
      void this.refreshFeed();
    }
  }

  toggleHidden(): void {
    this.setHidden(!this.hiddenByUser());
  }

  startClientCall(method: string, url: string): { id: string; startedPerf: number } {
    const id = `cli-${++this.callCounter}-${Date.now()}`;
    const entry: ClientApiCallLog = {
      id,
      method: method.toUpperCase(),
      url,
      status: 'PENDING',
      clientMs: null,
      serverMs: null,
      traceId: '',
      serverRuntime: 'FastAPI',
      redisMode: '',
      dbBackend: '',
      startedAt: new Date().toISOString(),
      pending: true,
    };
    this.clientCalls.update((list) => [entry, ...list].slice(0, 45));
    return { id, startedPerf: performance.now() };
  }

  finishClientCall(
    handle: { id: string; startedPerf: number },
    info: {
      status: number | 'ERROR';
      serverMs?: number | null;
      traceId?: string;
      serverRuntime?: string;
      redisMode?: string;
      dbBackend?: string;
    }
  ): void {
    const clientMs = Math.max(1, Math.round((performance.now() - handle.startedPerf) * 100) / 100);
    this.clientCalls.update((list) =>
      list.map((item) =>
        item.id === handle.id
          ? {
              ...item,
              status: info.status,
              clientMs,
              serverMs: info.serverMs ?? item.serverMs,
              traceId: info.traceId ?? item.traceId,
              serverRuntime: info.serverRuntime || item.serverRuntime,
              redisMode: info.redisMode || item.redisMode,
              dbBackend: info.dbBackend || item.dbBackend,
              pending: false,
            }
          : item
      )
    );
    this.scheduleFeedRefresh();
  }

  clearLogs(): void {
    this.clientCalls.set([]);
  }

  scheduleFeedRefresh(): void {
    if (!this.brandingSvc.isDemoDebugActive() || this.hiddenByUser()) return;
    if (this.refreshTimer) clearTimeout(this.refreshTimer);
    this.refreshTimer = setTimeout(() => {
      void this.refreshFeed();
    }, 280);
  }

  async refreshFeed(): Promise<void> {
    if (!this.brandingSvc.isDemoDebugActive()) return;
    this.loadingFeed.set(true);
    this.lastFeedError.set('');
    try {
      const resp = await fetch(resolveApiUrl('/api/v1/masters/demo-debug-feed'));
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = (await resp.json()) as DemoDebugFeed;
      this.feed.set(data);
    } catch (e: any) {
      this.lastFeedError.set(e?.message || 'Unable to fetch telemetry feed');
    } finally {
      this.loadingFeed.set(false);
    }
  }
}
