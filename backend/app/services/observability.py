from __future__ import annotations

import importlib.util
import os
import time
from datetime import datetime, timezone
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterator

try:
    from opentelemetry import trace
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult

    _OTEL_PACKAGES_AVAILABLE = True
except ImportError:
    trace = None  # type: ignore[assignment]
    FastAPIInstrumentor = None  # type: ignore[assignment]
    Resource = None  # type: ignore[assignment]
    ReadableSpan = Any  # type: ignore[assignment,misc]
    TracerProvider = None  # type: ignore[assignment]
    BatchSpanProcessor = None  # type: ignore[assignment]
    SimpleSpanProcessor = None  # type: ignore[assignment]
    SpanExporter = object  # type: ignore[assignment,misc]
    SpanExportResult = None  # type: ignore[assignment]
    _OTEL_PACKAGES_AVAILABLE = False

from app.core.config import get_settings
from app.services.guardrails_service import mask_pii_dict, mask_pii_text

_RECENT_OTEL_SPANS: deque[dict[str, Any]] = deque(maxlen=80)
_RECENT_LIVE_PROCESS_TRACES: deque[dict[str, Any]] = deque(maxlen=120)
_OTEL_INITIALIZED = False
_LANGFUSE_CLIENT: Any = None
_LANGFUSE_INIT_ATTEMPTED = False


_ROUTE_ARCHITECTURE_MAP: list[tuple[str, dict[str, Any]]] = [
    (
        "/api/v1/auth/login",
        {
            "category": "API",
            "title": "JWT Auth & RBAC Session Mint",
            "code_ref": "backend/app/api/v1/auth.py :: login()",
            "layers": ["Angular HttpClient", "FastAPI Auth Router", "Argon2/Bcrypt", "JWT + Redis Session", "SQLAlchemy User"],
            "mcp_tool": None,
            "langgraph_node": None,
            "ai_engine": None,
            "snippet": "user = verify_password(body.password, row.password_hash)\ntoken = create_access_token(sub=row.id, role=row.role)\nawait cache_session_redis(token, ttl=session_ttl)",
        },
    ),
    (
        "/api/v1/auth/sso",
        {
            "category": "API",
            "title": "SSO / OIDC PKCE Callback",
            "code_ref": "backend/app/api/v1/auth.py :: sso_callback()",
            "layers": ["OIDC Callback", "FastAPI Auth Router", "RBAC Permissions", "Redis Session"],
            "mcp_tool": None,
            "langgraph_node": None,
            "ai_engine": None,
            "snippet": "role = validate_sso_role(body.role)\npermissions = await get_role_permissions(db, role)\nreturn TokenResponse(access_token=jwt, user=profile)",
        },
    ),
    (
        "/api/v1/otr/jan-aadhaar/send-otp",
        {
            "category": "MCP",
            "title": "Jan Aadhaar OTP Dispatch (Mock JSON / Live API)",
            "code_ref": "backend/app/services/jan_aadhaar.py :: send_jan_aadhaar_otp()",
            "layers": ["Angular Signal", "FastAPI OTR", "JanAadhaarService", "Redis OTP (300s TTL)", "Guardrails PII Mask"],
            "mcp_tool": "sync_jan_aadhaar_tool (FastMCP)",
            "langgraph_node": "jan_aadhaar_sync",
            "ai_engine": None,
            "snippet": "otp = generate_otp(6)\nawait redis.set(f'jan_otp:{user_id}:{jan_id}', otp, ex=300)\nmembers = mask_member_names(sample['members'])",
        },
    ),
    (
        "/api/v1/otr/jan-aadhaar/verify-otp",
        {
            "category": "LANGGRAPH",
            "title": "Jan Aadhaar OTP Verify -> LangGraph + FastMCP Prefill",
            "code_ref": "backend/app/api/v1/otr.py :: verify_jan_aadhaar_otp()",
            "layers": ["FastAPI OTR", "Redis OTP Check", "FastMCP sync_jan_aadhaar_tool", "LangGraph OTRState", "Guardrails AI"],
            "mcp_tool": "sync_jan_aadhaar_tool",
            "langgraph_node": "draft_init -> domicile_router(RJ) -> jan_aadhaar_sync -> guardrails_check -> ready_for_edit",
            "ai_engine": None,
            "snippet": "verify_redis_otp(user_id, jan_id, otp)\nstate = await run_otr_langgraph(domicile_type='RAJASTHAN', ...)\nreturn normalized_rajasthan_prefill",
        },
    ),
    (
        "/api/v1/otr/sync-jan-aadhaar",
        {
            "category": "LANGGRAPH",
            "title": "Rajasthan Jan Aadhaar Profile Sync",
            "code_ref": "backend/app/api/v1/otr.py :: sync_jan_aadhaar_endpoint()",
            "layers": ["FastAPI OTR", "FastMCP Domain Tool", "LangGraph StateGraph", "PostgreSQL District Lookup"],
            "mcp_tool": "sync_jan_aadhaar_tool + lookup_rajasthan_district",
            "langgraph_node": "draft_init -> jan_aadhaar_sync -> guardrails_check -> vector_rag_check",
            "ai_engine": None,
            "snippet": "res = await sync_jan_aadhaar_profile(db, jan_id)\nstate = await run_otr_langgraph(domicile_type='RAJASTHAN', extracted_profile=res)",
        },
    ),
    (
        "/api/v1/otr/parse-document",
        {
            "category": "LLM_SLM",
            "title": "Layout OCR + Vision SLM Identity Extraction (Out-of-RJ)",
            "code_ref": "backend/app/services/ocr_pipeline.py :: extract_identity_from_document()",
            "layers": ["FastAPI OTR", "Docling / Surya OCR", "LiteLLM / Ollama Vision SLM", "PydanticAI Schema", "LangGraph"],
            "mcp_tool": None,
            "langgraph_node": "draft_init -> domicile_router(OOR) -> docling_surya_ocr -> guardrails_check -> ready_for_edit",
            "ai_engine": "Ollama Vision SLM / Docling + Surya OCR + PydanticAI",
            "snippet": "ocr_raw = await run_ocr_or_vision_slm(blob_bytes, doc_type)\nextracted = ExtractedIdentitySchema.model_validate(ocr_raw)\nawait run_otr_langgraph(domicile_type='OUT_OF_RAJASTHAN', confidence=extracted.confidence)",
        },
    ),
    (
        "/api/v1/otr/me",
        {
            "category": "API",
            "title": "Master OTR Profile Load / Save & Mint OTR ID",
            "code_ref": "backend/app/api/v1/otr.py :: upsert_my_otr()",
            "layers": ["FastAPI OTR", "Pydantic Validation", "Guardrails Mask", "SQLAlchemy StudentProfile", "WorkflowAuditEvent"],
            "mcp_tool": "lookup_rajasthan_district",
            "langgraph_node": "ready_for_edit",
            "ai_engine": None,
            "snippet": "validate_standard_inputs(mobile, pincode, ifsc, doc_no)\notr_number = profile.otr_number or f'OTR{year}{uuid_hex[:6]}'\nawait record_audit_event(db, entity_type='OTR', step_name='save_master_otr')",
        },
    ),
    (
        "/api/v1/applications/calculate-fee",
        {
            "category": "MCP",
            "title": "Deterministic Subject & Domicile Fee Engine",
            "code_ref": "backend/app/services/fee_engine.py :: calculate_application_fee()",
            "layers": ["FastAPI Applications", "FastMCP compute_subject_fees_tool", "Course & Late-Fee Rules"],
            "mcp_tool": "compute_subject_fees_tool",
            "langgraph_node": None,
            "ai_engine": None,
            "snippet": "if domicile_type == 'RAJASTHAN' and is_gender_fee_exempt:\n    return FeeBreakdown(grand_total=Decimal('0.00'), is_exempt=True)\ntotal = base + theory_fee*th_cnt + practical_fee*pr_cnt + late_fee",
        },
    ),
    (
        "/api/v1/applications",
        {
            "category": "API",
            "title": "Course Application Submit / Draft / Snapshot",
            "code_ref": "backend/app/api/v1/applications.py :: create_or_update_application()",
            "layers": ["OTR Prerequisite Gate", "Schedule Window Guard", "Mandatory Doc Rules", "FeeEngine", "DB Commit"],
            "mcp_tool": "compute_subject_fees_tool",
            "langgraph_node": "fee_schedule_guard -> operator_review (HITL)",
            "ai_engine": None,
            "snippet": "require_master_otr_profile(profile)\nverify_open_schedule(now, open_date, close_date)\nbreakdown = calculate_application_fee(...)\nsnapshot = build_submitted_profile_snapshot(profile)",
        },
    ),
    (
        "/api/v1/rag",
        {
            "category": "LLM_SLM",
            "title": "Agentic Vector RAG + Guided AI Form Assistant",
            "code_ref": "backend/app/api/v1/rag.py :: ask_rag_assistant()",
            "layers": ["Guardrails Injection Check", "Vector Knowledge Cosine Search", "Ollama SLM / LiteLLM", "OpenTelemetry Span"],
            "mcp_tool": "compute_subject_fees_tool",
            "langgraph_node": "vector_rag_check",
            "ai_engine": "Ollama SLM (Local) / RAG Vector Index",
            "snippet": "guardrails.block_prompt_injection(question)\nchunks = search_vector_knowledge(db, question, top_k=4)\nanswer = await invoke_slm_with_live_student_context(chunks, student_ctx)",
        },
    ),
    (
        "/api/v1/operator",
        {
            "category": "LANGGRAPH",
            "title": "Operator HITL Verification & Enrollment Mint",
            "code_ref": "backend/app/api/v1/operator.py :: review_application()",
            "layers": ["RBAC operator:approve/reject", "AI Photo/Doc Inspector", "Deterministic ENR Mint", "Audit Event"],
            "mcp_tool": None,
            "langgraph_node": "operator_review (HITL) -> enrollment_mint",
            "ai_engine": "AI Photo & Eligibility Inspector",
            "snippet": "if decision == 'APPROVED':\n    enr = f'ENR-{yy}-{stream_code}-{course_code}-{seq:04d}'\nawait record_audit_event(db, entity_type='APPLICATION', actor_type='OPERATOR')",
        },
    ),
    (
        "/api/v1/admin",
        {
            "category": "API",
            "title": "Admin Command Center Control Plane",
            "code_ref": "backend/app/api/v1/admin.py",
            "layers": ["RBAC Admin Guard", "SQLAlchemy Config", "Redis / Vector / Branding", "WorkflowAuditEvent"],
            "mcp_tool": None,
            "langgraph_node": None,
            "ai_engine": None,
            "snippet": "Depends(require_permission('admin:...'))\nawait db.commit()\nawait record_audit_event(db, actor_type='ADMIN')",
        },
    ),
    (
        "/api/v1/storage",
        {
            "category": "API",
            "title": "Encrypted Presigned Object Upload / Blob Stream",
            "code_ref": "backend/app/api/v1/storage.py",
            "layers": ["File Size/MIME Validator", "SHA-256 Checksum", "AI Photo Pre-Check", "Object Storage"],
            "mcp_tool": None,
            "langgraph_node": None,
            "ai_engine": "AI Photo Check (Optional)",
            "snippet": "_validate_upload_metadata(category, filename, mime_type, size)\npresign = issue_presigned_url(user_id, category)",
        },
    ),
    (
        "/api/v1/masters",
        {
            "category": "API",
            "title": "Masters, Schedules, Branding & Notices Bootstrap",
            "code_ref": "backend/app/api/v1/masters.py",
            "layers": ["FastAPI Masters", "SQLAlchemy Read", "Late-Fee Schedule Evaluator"],
            "mcp_tool": None,
            "langgraph_node": None,
            "ai_engine": None,
            "snippet": "bootstrap = load_active_courses_streams_districts_schedules()\nevaluate_schedule_late_fee(now, open_date, close_date)",
        },
    ),
]


def resolve_code_metadata(method: str, path: str) -> dict[str, Any]:
    """Return real code path, architecture layers, MCP, LangGraph, and AI metadata for an API path."""
    for prefix, meta in _ROUTE_ARCHITECTURE_MAP:
        if path.startswith(prefix):
            return dict(meta)
    return {
        "category": "API",
        "title": f"{method.upper()} {path}",
        "code_ref": "backend/app/main.py :: FastAPI Router",
        "layers": ["Angular HttpClient", "FastAPI ASGI", "OpenTelemetry Span"],
        "mcp_tool": None,
        "langgraph_node": None,
        "ai_engine": None,
        "snippet": f"# {method.upper()} {path}\nresponse = await call_next(request)",
    }


def record_live_execution_step(
    *,
    category: str,
    title: str,
    method: str = "INTERNAL",
    path: str = "",
    status_code: int = 200,
    latency_ms: float | int = 0,
    actor_role: str | None = None,
    trace_id: str | None = None,
    code_ref: str | None = None,
    layers: list[str] | None = None,
    mcp_tool: str | None = None,
    langgraph_node: str | None = None,
    ai_engine: str | None = None,
    model_used: str | None = None,
    token_usage: dict[str, Any] | None = None,
    summary: dict[str, Any] | str | None = None,
    snippet: str | None = None,
) -> None:
    """Record a PII-masked live execution trace for the Admin-controlled Demo Debug Split-Screen."""
    safe_summary: Any = ""
    if isinstance(summary, dict):
        safe_summary = mask_pii_dict(summary)
    elif summary is not None:
        safe_summary = mask_pii_text(str(summary))[:320]

    _RECENT_LIVE_PROCESS_TRACES.appendleft(
        {
            "id": f"tr-{int(time.time() * 1000)}-{len(_RECENT_LIVE_PROCESS_TRACES)}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "category": category,
            "title": title,
            "method": method.upper(),
            "path": path,
            "status_code": status_code,
            "latency_ms": round(float(latency_ms or 0), 2),
            "actor_role": actor_role or "public",
            "trace_id": trace_id or get_current_otel_trace_id() or "",
            "code_ref": code_ref or "",
            "layers": layers or [],
            "mcp_tool": mcp_tool,
            "langgraph_node": langgraph_node,
            "ai_engine": ai_engine,
            "model_used": model_used,
            "token_usage": token_usage,
            "summary": safe_summary,
            "snippet": snippet or "",
        }
    )


def get_live_execution_traces(limit: int = 45) -> list[dict[str, Any]]:
    return list(_RECENT_LIVE_PROCESS_TRACES)[:limit]


class RingBufferSpanExporter(SpanExporter):
    """In-process OpenTelemetry span exporter so Admin UI can inspect live OTel spans with zero external infra."""

    def export(self, spans: list[ReadableSpan]) -> SpanExportResult:  # type: ignore[override]
        for s in spans:
            ctx = s.get_span_context()
            dur_ms = 0.0
            if s.start_time and s.end_time:
                dur_ms = round((s.end_time - s.start_time) / 1_000_000, 2)
            _RECENT_OTEL_SPANS.appendleft(
                {
                    "name": s.name,
                    "trace_id": format(ctx.trace_id, "032x") if ctx else "",
                    "span_id": format(ctx.span_id, "016x") if ctx else "",
                    "duration_ms": dur_ms,
                    "status": s.status.status_code.name if s.status else "UNSET",
                    "attributes": {k: str(v)[:120] for k, v in (s.attributes or {}).items()},
                }
            )
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


def init_observability() -> None:
    """Initialize OpenTelemetry SDK, LangSmith env bridge, and optional Langfuse client."""
    global _OTEL_INITIALIZED, _LANGFUSE_CLIENT, _LANGFUSE_INIT_ATTEMPTED
    settings = get_settings()

    if not _OTEL_INITIALIZED and _OTEL_PACKAGES_AVAILABLE:
        resource = Resource.create(
            {
                "service.name": settings.OTEL_SERVICE_NAME,
                "service.owner": settings.APP_OWNER,
                "deployment.mode": "local_free",
            }
        )
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(SimpleSpanProcessor(RingBufferSpanExporter()))

        if settings.OTEL_EXPORTER_OTLP_ENDPOINT.strip():
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

                otlp = OTLPSpanExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT.strip())
                provider.add_span_processor(BatchSpanProcessor(otlp))
            except Exception:
                pass

        trace.set_tracer_provider(provider)
        _OTEL_INITIALIZED = True

    if settings.LANGSMITH_API_KEY.strip():
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
        os.environ.setdefault("LANGSMITH_API_KEY", settings.LANGSMITH_API_KEY.strip())
        os.environ.setdefault("LANGSMITH_PROJECT", settings.LANGSMITH_PROJECT)

    if not _LANGFUSE_INIT_ATTEMPTED:
        _LANGFUSE_INIT_ATTEMPTED = True
        if settings.LANGFUSE_PUBLIC_KEY.strip() and settings.LANGFUSE_SECRET_KEY.strip():
            try:
                from langfuse import Langfuse

                _LANGFUSE_CLIENT = Langfuse(
                    public_key=settings.LANGFUSE_PUBLIC_KEY.strip(),
                    secret_key=settings.LANGFUSE_SECRET_KEY.strip(),
                    host=settings.LANGFUSE_HOST.strip() or "https://cloud.langfuse.com",
                )
            except Exception:
                _LANGFUSE_CLIENT = None


def instrument_fastapi_app(app: Any) -> None:
    init_observability()
    if _OTEL_PACKAGES_AVAILABLE and not getattr(app.state, "_otel_instrumented", False):
        FastAPIInstrumentor.instrument_app(app)
        app.state._otel_instrumented = True


def get_current_otel_trace_id() -> str | None:
    if not _OTEL_PACKAGES_AVAILABLE or trace is None:
        return None
    span = trace.get_current_span()
    if span is None:
        return None
    ctx = span.get_span_context()
    if ctx and ctx.is_valid and ctx.trace_id:
        return f"otel-{format(ctx.trace_id, '032x')}"
    return None


@contextmanager
def trace_ai_operation(
    name: str,
    *,
    run_type: str = "chain",
    inputs: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """
    Unified zero-cost tracing span across:
    1. OpenTelemetry (always active locally + OTLP if configured)
    2. LangSmith RunTree (live export when LANGSMITH_API_KEY is set)
    3. Langfuse trace/span (live export when LANGFUSE_PUBLIC_KEY + SECRET_KEY are set)
    """
    init_observability()
    settings = get_settings()
    safe_inputs = mask_pii_dict(inputs or {})
    safe_meta = mask_pii_dict(metadata or {})
    result_box: dict[str, Any] = {"outputs": {}, "model": safe_meta.get("model", "")}
    t0 = time.perf_counter()

    if not _OTEL_PACKAGES_AVAILABLE or trace is None:
        try:
            yield result_box
        finally:
            result_box["latency_ms"] = max(1, int((time.perf_counter() - t0) * 1000))
        return

    tracer = trace.get_tracer("student_otr.ai")

    with tracer.start_as_current_span(f"ai.{name}") as otel_span:
        otel_span.set_attribute("ai.run_type", run_type)
        for k, v in safe_meta.items():
            otel_span.set_attribute(f"ai.{k}", str(v)[:120])
        ctx = otel_span.get_span_context()
        result_box["otel_trace_id"] = format(ctx.trace_id, "032x") if ctx else ""

        ls_run = None
        if settings.LANGSMITH_API_KEY.strip():
            try:
                from langsmith.run_trees import RunTree

                ls_run = RunTree(
                    name=name,
                    run_type=run_type,
                    inputs=safe_inputs,
                    project_name=settings.LANGSMITH_PROJECT,
                    extra={"metadata": safe_meta},
                )
                ls_run.post()
            except Exception:
                ls_run = None

        try:
            yield result_box
            dur_ms = max(1, round((time.perf_counter() - t0) * 1000, 2))
            result_box["latency_ms"] = int(dur_ms)
            record_live_execution_step(
                category="LLM_SLM",
                title=f"AI Operation: {name}",
                method="AI_ENGINE",
                path=f"ai://{name}",
                status_code=200,
                latency_ms=dur_ms,
                trace_id=result_box.get("otel_trace_id") or "",
                code_ref="backend/app/services/observability.py :: trace_ai_operation()",
                layers=["Guardrails AI", "Vector RAG / OCR", "Ollama SLM / LiteLLM", "OpenTelemetry Span"],
                ai_engine=str(result_box.get("engine") or run_type),
                model_used=str(result_box.get("model") or safe_meta.get("model") or "local-slm"),
                token_usage=result_box.get("token_usage"),
                summary={"inputs": safe_inputs, "outputs": mask_pii_dict(result_box.get("outputs") or {})},
            )
            if ls_run is not None:
                try:
                    ls_run.end(outputs=mask_pii_dict(result_box.get("outputs") or {}))
                    ls_run.patch()
                except Exception:
                    pass
            if _LANGFUSE_CLIENT is not None:
                try:
                    _LANGFUSE_CLIENT.create_event(
                        name=f"ai.{name}",
                        input=safe_inputs,
                        output=mask_pii_dict(result_box.get("outputs") or {}),
                        metadata={**safe_meta, "duration_ms": int((time.perf_counter() - t0) * 1000)},
                    )
                except Exception:
                    pass
        except Exception as exc:
            otel_span.record_exception(exc)
            if ls_run is not None:
                try:
                    ls_run.end(error=mask_pii_text(str(exc)))
                    ls_run.patch()
                except Exception:
                    pass
            raise


def get_observability_status() -> dict[str, Any]:
    init_observability()
    settings = get_settings()
    return {
        "opentelemetry": {
            "sdk_installed": importlib.util.find_spec("opentelemetry.sdk") is not None,
            "fastapi_instrumented": True,
            "mode": "OTLP + Local RingBuffer" if settings.OTEL_EXPORTER_OTLP_ENDPOINT else "Local RingBuffer (Free)",
            "service_name": settings.OTEL_SERVICE_NAME,
            "recent_spans_count": len(_RECENT_OTEL_SPANS),
            "recent_spans": list(_RECENT_OTEL_SPANS)[:15],
        },
        "langsmith": {
            "sdk_installed": importlib.util.find_spec("langsmith") is not None,
            "live_cloud_enabled": bool(settings.LANGSMITH_API_KEY.strip()),
            "project": settings.LANGSMITH_PROJECT,
            "mode": "Live LangSmith Cloud" if settings.LANGSMITH_API_KEY.strip() else "SDK Ready (Add free LANGSMITH_API_KEY)",
        },
        "langfuse": {
            "sdk_installed": importlib.util.find_spec("langfuse") is not None,
            "live_enabled": _LANGFUSE_CLIENT is not None,
            "host": settings.LANGFUSE_HOST,
            "mode": "Live Langfuse" if _LANGFUSE_CLIENT is not None else "SDK Ready (Add free Langfuse keys or self-host)",
        },
        "deepeval": {
            "sdk_installed": importlib.util.find_spec("deepeval") is not None,
            "mode": "Installed (Local Ollama / Deterministic Judge)",
        },
    }
