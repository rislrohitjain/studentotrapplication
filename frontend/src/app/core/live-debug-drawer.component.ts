import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { AuthService } from './auth.service';
import { BrandingService } from './branding.service';
import { DevTelemetryService } from './dev-telemetry.service';

type DebugSubTab = 'all' | 'api' | 'graph' | 'ai' | 'code';

@Component({
  selector: 'app-live-debug-drawer',
  standalone: true,
  imports: [CommonModule],
  template: `
    <aside
      aria-label="Live Developer Architecture and Process Split Screen"
      class="w-full lg:w-[420px] xl:w-[470px] shrink-0 bg-slate-950 text-slate-100 rounded-2xl border-2 border-indigo-500/40 shadow-xl flex flex-col overflow-hidden h-[560px] lg:h-[calc(100dvh-135px)] lg:sticky lg:top-3"
    >
      <!-- Header -->
      <div class="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 px-3.5 py-2.5 border-b border-slate-800 space-y-1.5 shrink-0">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span
              class="h-2.5 w-2.5 rounded-full shrink-0"
              [class]="telemetry.inFlightCount() > 0 ? 'bg-amber-400 animate-ping' : 'bg-emerald-400'"
            ></span>
            <h2 class="text-xs font-extrabold tracking-wide text-white truncate">
              LIVE SYSTEM FLOW &amp; DEV INSPECTOR
            </h2>
            <span class="px-1.5 py-0.5 rounded bg-indigo-500/30 border border-indigo-400/50 text-[9px] font-bold text-indigo-200 uppercase shrink-0">
              DEMO DEBUG
            </span>
          </div>

          <div class="flex items-center gap-1 shrink-0">
            <button
              type="button"
              (click)="telemetry.refreshFeed()"
              title="Refresh live telemetry"
              class="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-[10px] font-bold text-slate-200 border border-slate-700 cursor-pointer"
            >
              {{ telemetry.loadingFeed() ? '...' : 'Refresh' }}
            </button>
            <button
              type="button"
              (click)="telemetry.clearLogs()"
              title="Clear client API log"
              class="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-[10px] font-bold text-slate-300 border border-slate-700 cursor-pointer"
            >
              Clear
            </button>
            <button
              type="button"
              (click)="telemetry.setHidden(true)"
              title="Hide split screen for this session (can re-enable from top header)"
              class="px-2 py-1 rounded-md bg-rose-600/80 hover:bg-rose-600 text-[10px] font-extrabold text-white cursor-pointer"
            >
              Hide &times;
            </button>
          </div>
        </div>

        <p class="text-[10px] leading-snug text-amber-200/90 bg-amber-500/10 border border-amber-400/25 rounded-lg px-2.5 py-1">
          {{ brandingSvc.branding().demo_debug_note || telemetry.feed()?.demo_debug_note }}
        </p>

        <!-- Runtime Meta Strip -->
        <div class="flex flex-wrap items-center gap-1.5 text-[10px]">
          <span class="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 font-semibold text-sky-300">
            Role: {{ auth.role() || 'public' }}
          </span>
          <span class="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 font-mono text-slate-300 truncate max-w-[130px]">
            Route: {{ router.url }}
          </span>
          @if (telemetry.lastCompletedCall(); as last) {
            <span class="px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-400/40 font-mono text-emerald-300">
              Client: {{ last.clientMs ?? '-' }}ms | Server: {{ last.serverMs ?? '-' }}ms
            </span>
          }
        </div>
      </div>

      <!-- Sub-Tab Navigation -->
      <div class="bg-slate-900/90 px-2 py-1.5 border-b border-slate-800 flex flex-wrap gap-1 text-[10px] font-bold shrink-0">
        @for (t of subTabs; track t.key) {
          <button
            type="button"
            (click)="activeSubTab.set(t.key)"
            [class]="activeSubTab() === t.key ? 'bg-indigo-600 text-white shadow' : 'bg-slate-800/80 text-slate-300 hover:bg-slate-800'"
            class="px-2.5 py-1 rounded-lg transition cursor-pointer"
          >
            {{ t.label }}
          </button>
        }
      </div>

      <!-- Scrollable Inspector Body -->
      <div class="flex-1 min-h-0 overflow-y-auto p-3 space-y-3 text-[11px]">
        <!-- TAB 1: UNIFIED LIVE FLOW -->
        @if (activeSubTab() === 'all') {
          <!-- Live Server Health Pills -->
          @if (telemetry.feed()?.servers?.length) {
            <div class="grid grid-cols-2 gap-1.5">
              @for (srv of telemetry.feed()!.servers; track srv.name) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 px-2 py-1.5">
                  <div class="flex items-center justify-between gap-1">
                    <span class="font-bold text-[10px] text-slate-200 truncate">{{ srv.name }}</span>
                    <span
                      class="px-1.5 py-0.2 rounded text-[8px] font-extrabold shrink-0"
                      [class]="srv.status === 'ONLINE' || srv.status === 'CONNECTED' ? 'bg-emerald-500/20 text-emerald-300' : 'bg-amber-500/20 text-amber-300'"
                    >
                      {{ srv.status }}
                    </span>
                  </div>
                  <div class="text-[9px] font-mono text-indigo-300 truncate">{{ srv.endpoint }}</div>
                </div>
              }
            </div>
          }

          <!-- Client Calls Live -->
          <div class="space-y-1.5">
            <div class="flex items-center justify-between text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
              <span>Live Browser &harr; FastAPI Calls ({{ telemetry.clientCalls().length }})</span>
              @if (telemetry.inFlightCount() > 0) {
                <span class="text-amber-300 animate-pulse">{{ telemetry.inFlightCount() }} running...</span>
              }
            </div>
            @for (call of telemetry.clientCalls().slice(0, 6); track call.id) {
              <div class="rounded-lg bg-slate-900/90 border border-slate-800 px-2.5 py-1.5 flex items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="flex items-center gap-1.5">
                    <span class="px-1.5 py-0.5 rounded bg-slate-800 font-mono text-[9px] font-bold text-sky-300">{{ call.method }}</span>
                    <span class="font-mono text-[10px] text-slate-200 truncate">{{ call.url }}</span>
                  </div>
                  <div class="text-[9px] text-slate-400 font-mono truncate">
                    {{ call.traceId ? 'trace: ' + call.traceId : 'awaiting response...' }}
                    {{ call.redisMode ? ' · ' + call.redisMode : '' }}
                  </div>
                </div>
                <div class="text-right shrink-0 font-mono text-[10px]">
                  <span
                    class="px-1.5 py-0.5 rounded font-bold"
                    [class]="call.pending ? 'bg-amber-500/20 text-amber-300' : (+call.status >= 400 || call.status === 'ERROR') ? 'bg-rose-500/20 text-rose-300' : 'bg-emerald-500/20 text-emerald-300'"
                  >
                    {{ call.status }}
                  </span>
                  <div class="text-[9px] text-slate-400 mt-0.5">
                    {{ call.clientMs !== null ? call.clientMs + 'ms' : '...' }}
                    @if (call.serverMs !== null) {
                      <span class="text-indigo-300"> (srv {{ call.serverMs }}ms)</span>
                    }
                  </div>
                </div>
              </div>
            } @empty {
              <div class="text-[10px] text-slate-500 italic">Trigger any login, OTP, OCR, or form action to see live timing.</div>
            }
          </div>

          <!-- Backend Process Execution Feed (API / MCP / LangGraph / LLM / Code) -->
          <div class="space-y-2">
            <div class="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
              Backend Stack Execution (API, MCP, LangGraph, LLM/SLM, Code)
            </div>
            @for (tr of telemetry.feed()?.recent_executions?.slice(0, 12) || []; track tr.id) {
              <div
                (click)="selectedTraceId.set(tr.id)"
                class="rounded-xl border p-2.5 space-y-1.5 cursor-pointer transition"
                [class]="selectedTraceId() === tr.id ? 'bg-indigo-950/50 border-indigo-400' : 'bg-slate-900 border-slate-800 hover:border-slate-700'"
              >
                <div class="flex items-start justify-between gap-2">
                  <div class="min-w-0">
                    <div class="flex flex-wrap items-center gap-1">
                      <span class="px-1.5 py-0.5 rounded bg-indigo-500/25 text-indigo-200 font-bold text-[9px]">{{ tr.category }}</span>
                      <span class="px-1.5 py-0.5 rounded bg-slate-800 text-sky-300 font-mono text-[9px]">{{ tr.method }}</span>
                      <span class="font-bold text-white text-[11px] truncate">{{ tr.title }}</span>
                    </div>
                    <div class="text-[10px] font-mono text-slate-400 truncate mt-0.5">{{ tr.path }}</div>
                  </div>
                  <div class="text-right shrink-0 font-mono text-[10px]">
                    <span
                      class="px-1.5 py-0.5 rounded font-bold"
                      [class]="tr.status_code >= 400 ? 'bg-rose-500/20 text-rose-300' : 'bg-emerald-500/20 text-emerald-300'"
                    >
                      {{ tr.status_code }}
                    </span>
                    <div class="text-amber-300 font-bold text-[10px] mt-0.5">{{ tr.latency_ms }} ms</div>
                  </div>
                </div>

                @if (tr.layers.length) {
                  <div class="flex flex-wrap items-center gap-1 text-[9px]">
                    @for (layer of tr.layers; track layer; let last = $last) {
                      <span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-200">{{ layer }}</span>
                      @if (!last) {
                        <span class="text-slate-500">&rarr;</span>
                      }
                    }
                  </div>
                }

                <div class="flex flex-wrap gap-1.5 text-[9px] font-mono">
                  @if (tr.mcp_tool) {
                    <span class="px-1.5 py-0.5 rounded bg-cyan-500/15 border border-cyan-500/30 text-cyan-200">MCP: {{ tr.mcp_tool }}</span>
                  }
                  @if (tr.langgraph_node) {
                    <span class="px-1.5 py-0.5 rounded bg-violet-500/15 border border-violet-500/30 text-violet-200">LangGraph: {{ tr.langgraph_node }}</span>
                  }
                  @if (tr.model_used || tr.ai_engine) {
                    <span class="px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-200">AI: {{ tr.model_used || tr.ai_engine }}</span>
                  }
                </div>

                @if (tr.code_ref) {
                  <div class="text-[9px] font-mono text-amber-300/90 truncate">Code: {{ tr.code_ref }}</div>
                }
                @if (tr.snippet && selectedTraceId() === tr.id) {
                  <pre class="bg-black/60 border border-slate-800 rounded-lg p-2 text-[9px] font-mono text-emerald-300 overflow-x-auto whitespace-pre-wrap">{{ tr.snippet }}</pre>
                }
              </div>
            }
          </div>
        }

        <!-- TAB 2: API & TIMING -->
        @if (activeSubTab() === 'api') {
          <div class="space-y-2">
            <div class="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
              HTTP Request &amp; Server Timing Matrix
            </div>
            <div class="space-y-1.5">
              @for (call of telemetry.clientCalls(); track call.id) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 p-2 space-y-1">
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-mono font-bold text-sky-300">{{ call.method }} {{ call.url }}</span>
                    <span
                      class="px-1.5 py-0.5 rounded text-[9px] font-bold"
                      [class]="call.pending ? 'bg-amber-500/20 text-amber-300' : (+call.status >= 400 || call.status === 'ERROR') ? 'bg-rose-500/20 text-rose-300' : 'bg-emerald-500/20 text-emerald-300'"
                    >
                      {{ call.status }}
                    </span>
                  </div>
                  <div class="flex flex-wrap justify-between text-[9px] font-mono text-slate-400">
                    <span>Browser: <strong class="text-white">{{ call.clientMs ?? '...' }} ms</strong> | FastAPI: <strong class="text-indigo-300">{{ call.serverMs ?? '-' }} ms</strong></span>
                    <span>{{ call.dbBackend }} {{ call.redisMode }}</span>
                  </div>
                  @if (call.traceId) {
                    <div class="text-[9px] font-mono text-slate-500 truncate">Trace: {{ call.traceId }}</div>
                  }
                </div>
              }
            </div>

            @if (telemetry.feed()?.observability?.recent_spans?.length) {
              <div class="pt-2 border-t border-slate-800 space-y-1.5">
                <div class="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
                  OpenTelemetry Live Spans ({{ telemetry.feed()!.observability!.otel_mode }})
                </div>
                @for (sp of telemetry.feed()!.observability!.recent_spans; track sp.span_id) {
                  <div class="rounded-lg bg-slate-900 border border-slate-800 px-2.5 py-1.5 flex justify-between items-center text-[10px]">
                    <span class="font-mono text-slate-200 truncate">{{ sp.name }}</span>
                    <span class="font-mono text-amber-300 shrink-0">{{ sp.duration_ms }} ms</span>
                  </div>
                }
              </div>
            }
          </div>
        }

        <!-- TAB 3: LANGGRAPH & FASTMCP -->
        @if (activeSubTab() === 'graph') {
          <div class="space-y-3">
            <div class="rounded-xl bg-slate-900 border border-violet-500/30 p-3 space-y-2">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-violet-300">
                LangGraph StateGraph Pipeline
              </div>
              <div class="text-[10px] font-mono text-slate-400">{{ telemetry.feed()?.langgraph_pipeline?.graph }}</div>
              <div class="flex flex-wrap gap-1.5">
                @for (node of telemetry.feed()?.langgraph_pipeline?.nodes || []; track node) {
                  <span
                    class="px-2 py-1 rounded-lg border text-[10px] font-mono"
                    [class]="isNodeActive(node) ? 'bg-violet-600 border-violet-400 text-white font-bold shadow' : 'bg-slate-800 border-slate-700 text-slate-300'"
                  >
                    {{ node }}
                  </span>
                }
              </div>
              @if (telemetry.feed()?.langgraph_pipeline?.latest_execution; as lg) {
                <div class="rounded-lg bg-black/50 border border-slate-800 p-2 text-[10px] font-mono text-emerald-300 space-y-0.5">
                  <div>Last Graph Run: {{ lg.title }} ({{ lg.latency_ms }} ms)</div>
                  <div class="text-slate-400">Path: {{ lg.langgraph_node }}</div>
                </div>
              }
            </div>

            <div class="rounded-xl bg-slate-900 border border-cyan-500/30 p-3 space-y-2">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-cyan-300">
                FastMCP Domain Server Tools
              </div>
              @for (tool of telemetry.feed()?.mcp_tools || []; track tool.tool) {
                <div class="rounded-lg bg-slate-950 border border-slate-800 p-2 space-y-0.5">
                  <div class="font-mono font-bold text-cyan-200">{{ tool.tool }}</div>
                  <div class="text-[10px] text-slate-300">{{ tool.purpose }}</div>
                  <div class="text-[9px] font-mono text-amber-300/80">{{ tool.code }}</div>
                </div>
              }
            </div>

            <div class="space-y-1.5">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
                Recent Persisted Workflow Audit Events
              </div>
              @for (ev of telemetry.feed()?.recent_audit_events || []; track ev.id) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 p-2 text-[10px] space-y-0.5">
                  <div class="flex justify-between gap-2">
                    <span class="font-bold text-white">{{ ev.entity_type }} · {{ ev.step_name }}</span>
                    <span class="font-mono text-emerald-300">{{ ev.latency_ms ? ev.latency_ms + 'ms' : ev.status }}</span>
                  </div>
                  <div class="text-[9px] font-mono text-slate-400">Actor: {{ ev.actor_type }} {{ ev.model_used ? '· Model: ' + ev.model_used : '' }}</div>
                </div>
              }
            </div>
          </div>
        }

        <!-- TAB 4: LLM / SLM / AI FLOWS -->
        @if (activeSubTab() === 'ai') {
          <div class="space-y-3">
            <div class="space-y-1.5">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-emerald-300">
                Configured LLM, SLM &amp; WebLLM Models
              </div>
              @for (m of telemetry.feed()?.llm_slm_models || []; track m.id) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 p-2 flex items-center justify-between gap-2">
                  <div class="min-w-0">
                    <div class="font-bold text-white truncate">{{ m.provider }} · {{ m.model_alias }}</div>
                    <div class="text-[9px] font-mono text-indigo-300 truncate">{{ m.model_id }} (max {{ m.max_tokens }} tok)</div>
                  </div>
                  <span
                    class="px-2 py-0.5 rounded text-[9px] font-extrabold shrink-0"
                    [class]="m.is_enabled ? 'bg-emerald-500/20 text-emerald-300' : 'bg-slate-800 text-slate-400'"
                  >
                    {{ m.is_enabled ? 'ENABLED' : 'OFF' }}
                  </span>
                </div>
              }
            </div>

            <div class="space-y-1.5">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-amber-300">
                Active AI Workflow Routing
              </div>
              @for (fl of telemetry.feed()?.ai_flows || []; track fl.flow_key) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 p-2">
                  <div class="flex justify-between gap-2">
                    <span class="font-bold text-white">{{ fl.display_name }}</span>
                    <span class="font-mono text-[9px] text-amber-300">{{ fl.engine_type }}</span>
                  </div>
                  <div class="text-[9px] font-mono text-slate-400">Model: {{ fl.model_id }} · Timeout: {{ fl.timeout_ms }}ms</div>
                </div>
              }
            </div>
          </div>
        }

        <!-- TAB 5: SERVERS & LIVE CODE -->
        @if (activeSubTab() === 'code') {
          <div class="space-y-3">
            <div class="space-y-1.5">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-sky-300">
                Connected Servers &amp; Infrastructure
              </div>
              @for (srv of telemetry.feed()?.servers || []; track srv.name) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 p-2 space-y-0.5">
                  <div class="flex justify-between items-center gap-2">
                    <span class="font-bold text-white">{{ srv.name }}</span>
                    <span class="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-bold text-[9px]">{{ srv.status }}</span>
                  </div>
                  <div class="text-[10px] font-mono text-indigo-300">{{ srv.endpoint }}</div>
                  <div class="text-[9px] text-slate-400">{{ srv.detail }}</div>
                </div>
              }
            </div>

            <div class="space-y-1.5">
              <div class="text-[10px] font-extrabold uppercase tracking-wider text-amber-300">
                Executed Backend Source Code Paths
              </div>
              @for (tr of telemetry.feed()?.recent_executions?.slice(0, 8) || []; track tr.id) {
                <div class="rounded-lg bg-slate-900 border border-slate-800 p-2 space-y-1">
                  <div class="flex justify-between items-center gap-2">
                    <span class="font-mono text-[10px] font-bold text-amber-300 truncate">{{ tr.code_ref }}</span>
                    <span class="font-mono text-[9px] text-emerald-300 shrink-0">{{ tr.latency_ms }} ms</span>
                  </div>
                  <div class="text-[9px] font-mono text-slate-400">{{ tr.method }} {{ tr.path }}</div>
                  @if (tr.snippet) {
                    <pre class="bg-black/70 border border-slate-800 rounded p-2 text-[9px] font-mono text-emerald-300 overflow-x-auto whitespace-pre-wrap">{{ tr.snippet }}</pre>
                  }
                </div>
              }
            </div>
          </div>
        }
      </div>
    </aside>
  `,
})
export class LiveDebugDrawerComponent implements OnInit, OnDestroy {
  readonly auth = inject(AuthService);
  readonly brandingSvc = inject(BrandingService);
  readonly telemetry = inject(DevTelemetryService);
  readonly router = inject(Router);

  readonly activeSubTab = signal<DebugSubTab>('all');
  readonly selectedTraceId = signal<string>('');

  readonly subTabs: Array<{ key: DebugSubTab; label: string }> = [
    { key: 'all', label: 'All Live Flow' },
    { key: 'api', label: 'API & Time' },
    { key: 'graph', label: 'LangGraph & MCP' },
    { key: 'ai', label: 'LLM / SLM' },
    { key: 'code', label: 'Servers & Code' },
  ];

  readonly activeNodesText = computed(() =>
    String(this.telemetry.feed()?.langgraph_pipeline?.latest_execution?.langgraph_node || '').toLowerCase()
  );

  private pollHandle: ReturnType<typeof setInterval> | null = null;

  ngOnInit(): void {
    void this.telemetry.refreshFeed();
    this.pollHandle = setInterval(() => {
      if (this.brandingSvc.isDemoDebugActive() && !this.telemetry.hiddenByUser()) {
        void this.telemetry.refreshFeed();
      }
    }, 5000);
  }

  ngOnDestroy(): void {
    if (this.pollHandle) {
      clearInterval(this.pollHandle);
      this.pollHandle = null;
    }
  }

  isNodeActive(node: string): boolean {
    const clean = node.replace(/\s*\(.*?\)/g, '').trim().toLowerCase();
    return !!clean && this.activeNodesText().includes(clean);
  }
}
