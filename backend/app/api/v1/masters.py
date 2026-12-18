from __future__ import annotations

from datetime import datetime, timezone

from decimal import Decimal
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis_client import is_using_fake_redis
from app.db.models import (
    AIFlowConfig,
    CourseDocumentRequirement,
    FormSchedule,
    LLMProviderConfig,
    MasterCourse,
    MasterDistrict,
    MasterGender,
    MasterState,
    MasterStream,
    MasterSubject,
    PortalBrandingConfig,
    PortalNotification,
    SEOConfig,
    ValidationRuleConfig,
    WorkflowAuditEvent,
)
from app.db.session import get_db
from app.services.fee_engine import evaluate_schedule_late_fee
from app.services.observability import get_live_execution_traces, get_observability_status

router = APIRouter(prefix="/masters", tags=["Master Data & Schedules"])


@router.get("/bootstrap")
async def get_masters_bootstrap(db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    genders = (await db.execute(select(MasterGender).where(MasterGender.is_deleted == False).order_by(MasterGender.id))).scalars().all()  # noqa: E712
    states = (await db.execute(select(MasterState).order_by(MasterState.is_home_state.desc(), MasterState.name))).scalars().all()
    rj_state = next((s for s in states if s.code == "RJ"), None)
    rj_districts = []
    if rj_state:
        rj_districts = (
            await db.execute(
                select(MasterDistrict)
                .where(
                    MasterDistrict.state_id == rj_state.id,
                    MasterDistrict.is_active == True,  # noqa: E712
                    MasterDistrict.is_deleted == False,  # noqa: E712
                )
                .order_by(MasterDistrict.name)
            )
        ).scalars().all()

    streams = (
        await db.execute(
            select(MasterStream)
            .where(MasterStream.is_active == True, MasterStream.is_deleted == False)  # noqa: E712
            .order_by(MasterStream.id)
        )
    ).scalars().all()
    courses = (
        await db.execute(
            select(MasterCourse)
            .where(MasterCourse.is_active == True, MasterCourse.is_deleted == False)  # noqa: E712
            .order_by(MasterCourse.id)
        )
    ).scalars().all()
    subjects = (
        await db.execute(
            select(MasterSubject)
            .where(MasterSubject.is_active == True, MasterSubject.is_deleted == False)  # noqa: E712
            .order_by(MasterSubject.id)
        )
    ).scalars().all()
    schedules = (
        await db.execute(select(FormSchedule).where(FormSchedule.is_active == True, FormSchedule.is_deleted == False))  # noqa: E712
    ).scalars().all()
    webllm_models = (
        await db.execute(
            select(LLMProviderConfig).where(
                LLMProviderConfig.provider == "WEBLLM",
                LLMProviderConfig.is_enabled == True,  # noqa: E712
                LLMProviderConfig.is_deleted == False,  # noqa: E712
            )
        )
    ).scalars().all()

    def _is_open(sch: FormSchedule) -> bool:
        od = sch.open_date if sch.open_date.tzinfo else sch.open_date.replace(tzinfo=timezone.utc)
        cd = sch.close_date if sch.close_date.tzinfo else sch.close_date.replace(tzinfo=timezone.utc)
        return od <= now <= cd

    def _schedule_fee_meta(sch: FormSchedule) -> tuple[str, float]:
        wstatus, lfee = evaluate_schedule_late_fee(
            now=now,
            open_date=sch.open_date,
            normal_close_date=sch.normal_close_date,
            late_fee_start_date=sch.late_fee_start_date,
            close_date=sch.close_date,
            late_fee_type=sch.late_fee_type,
            late_fee_amount=Decimal(sch.late_fee_amount),
        )
        return wstatus, float(lfee)

    rules = (
        await db.execute(
            select(ValidationRuleConfig).where(
                ValidationRuleConfig.is_enabled == True,  # noqa: E712
                ValidationRuleConfig.is_deleted == False,  # noqa: E712
            )
        )
    ).scalars().all()
    flows = (
        await db.execute(
            select(AIFlowConfig).where(AIFlowConfig.is_deleted == False)  # noqa: E712
        )
    ).scalars().all()
    doc_reqs = (
        await db.execute(
            select(CourseDocumentRequirement)
            .where(
                CourseDocumentRequirement.is_active == True,  # noqa: E712
                CourseDocumentRequirement.is_deleted == False,  # noqa: E712
            )
            .order_by(CourseDocumentRequirement.course_id.asc(), CourseDocumentRequirement.id.asc())
        )
    ).scalars().all()
    branding = (await db.execute(select(PortalBrandingConfig).where(PortalBrandingConfig.id == 1))).scalar_one_or_none()
    course_code_map = {c.id: c.code for c in courses}

    return {
        "running_year": get_settings().RUNNING_YEAR,
        "academic_year": get_settings().ACADEMIC_YEAR,
        "genders": [{"id": g.id, "code": g.code, "label": g.label, "is_fee_exempt": g.is_fee_exempt} for g in genders],
        "states": [{"id": s.id, "code": s.code, "name": s.name, "is_home_state": s.is_home_state} for s in states],
        "rajasthan_districts": [{"id": d.id, "state_id": d.state_id, "code": d.code, "name": d.name} for d in rj_districts],
        "streams": [{"id": st.id, "code": st.code, "label": st.label} for st in streams],
        "courses": [
            {
                "id": c.id,
                "code": c.code,
                "name": c.name,
                "base_fee": float(c.base_fee),
                "theory_subject_fee": float(c.theory_subject_fee),
                "practical_subject_fee": float(c.practical_subject_fee),
            }
            for c in courses
        ],
        "subjects": [
            {
                "id": sub.id,
                "course_id": sub.course_id,
                "code": sub.code,
                "name": sub.name,
                "subject_type": sub.subject_type,
            }
            for sub in subjects
        ],
        "schedules": [
            {
                "id": sch.id,
                "course_id": sch.course_id,
                "stream_id": sch.stream_id,
                "academic_year": sch.academic_year,
                "open_date": sch.open_date.isoformat(),
                "normal_close_date": sch.normal_close_date.isoformat() if sch.normal_close_date else None,
                "late_fee_start_date": sch.late_fee_start_date.isoformat() if sch.late_fee_start_date else None,
                "close_date": sch.close_date.isoformat(),
                "late_fee_type": sch.late_fee_type,
                "late_fee_amount": float(sch.late_fee_amount),
                "apply_late_fee_to_exempt": sch.apply_late_fee_to_exempt,
                "fee_window_status": _schedule_fee_meta(sch)[0],
                "current_late_fee": _schedule_fee_meta(sch)[1],
                "is_currently_open": _is_open(sch),
            }
            for sch in schedules
        ],
        "validation_rules": [
            {
                "rule_code": r.rule_code,
                "category": r.category,
                "title": r.title,
                "description": r.description,
                "rule_config": r.rule_config,
            }
            for r in rules
        ],
        "ai_flows": [
            {
                "flow_key": f.flow_key,
                "display_name": f.display_name,
                "engine_type": f.engine_type,
                "model_id": f.model_id,
                "is_enabled": f.is_enabled,
            }
            for f in flows
        ],
        "webllm_models": [
            {"alias": w.model_alias, "model_id": w.model_id, "max_tokens": w.max_tokens} for w in webllm_models
        ],
        "course_document_requirements": [
            {
                "id": r.id,
                "course_id": r.course_id,
                "course_code": course_code_map.get(r.course_id, "ALL") if r.course_id else "ALL",
                "doc_category": r.doc_category,
                "doc_label": r.doc_label,
                "eligibility_rule_text": r.eligibility_rule_text,
                "accepted_qualifications": r.accepted_qualifications or [],
                "is_mandatory": r.is_mandatory,
                "allowed_formats": r.allowed_formats,
                "max_size_mb": r.max_size_mb,
            }
            for r in doc_reqs
        ],
        "apply_ai_button_label": branding.apply_ai_button_label if branding else "Apply with Sathi",
    }


@router.get("/seo")
async def get_seo_for_route(
    route_path: str = Query(default="/"),
    db: AsyncSession = Depends(get_db),
):
    seo = (
        await db.execute(select(SEOConfig).where(SEOConfig.route_path == route_path, SEOConfig.is_deleted == False))  # noqa: E712
    ).scalar_one_or_none()
    if not seo:
        seo = (
            await db.execute(select(SEOConfig).where(SEOConfig.route_path == "/", SEOConfig.is_deleted == False))  # noqa: E712
        ).scalar_one_or_none()
    if not seo:
        return {
            "route_path": route_path,
            "meta_title": "Student OTR Portal | AI Forward Software Engineer - Rohit Jain",
            "meta_desc": "For learning purposes only.",
            "keywords": "OTR, Student Application",
            "robots_index": True,
        }
    return {
        "route_path": seo.route_path,
        "meta_title": seo.meta_title,
        "meta_desc": seo.meta_desc,
        "keywords": seo.keywords,
        "og_image_url": seo.og_image_url,
        "robots_index": seo.robots_index,
    }


@router.get("/branding")
async def get_public_branding(db: AsyncSession = Depends(get_db)):
    settings = get_settings()
    cfg = (await db.execute(select(PortalBrandingConfig).where(PortalBrandingConfig.id == 1))).scalar_one_or_none()
    default_note = (
        "The main purpose of below is showing the power and flow and time etc. things as Sr. Software Developer to clients for demo"
    )
    if not cfg:
        return {
            "portal_name": "Jain's Student OTR & Admission Portal",
            "portal_subtitle": "Easy 10th & 12th Form Portal | AI Forward Software Engineer - Rohit Jain",
            "apply_ai_button_label": "Apply with Sathi",
            "logo_url": "portal-logo.svg",
            "favicon_url": "favicon.svg",
            "portal_mode": "DEMO",
            "show_demo_accounts": True,
            "demo_debug_enabled": True,
            "public_debug_active": True,
            "demo_debug_note": default_note,
            "ai_photo_check_enabled": True,
            "ai_photo_strict_block": False,
            "ai_photo_provider": "AUTO",
            "running_year": settings.RUNNING_YEAR,
            "academic_year": settings.ACADEMIC_YEAR,
        }
    public_debug_active = cfg.portal_mode == "DEMO" and bool(cfg.demo_debug_enabled)
    return {
        "portal_name": cfg.portal_name,
        "portal_subtitle": cfg.portal_subtitle,
        "apply_ai_button_label": cfg.apply_ai_button_label,
        "logo_url": cfg.logo_url or "portal-logo.svg",
        "favicon_url": cfg.favicon_url or "favicon.svg",
        "portal_mode": cfg.portal_mode,
        "show_demo_accounts": cfg.show_demo_accounts,
        "demo_debug_enabled": bool(cfg.demo_debug_enabled),
        "public_debug_active": public_debug_active,
        "demo_debug_note": cfg.demo_debug_note or default_note,
        "ai_photo_check_enabled": cfg.ai_photo_check_enabled,
        "ai_photo_strict_block": cfg.ai_photo_strict_block,
        "ai_photo_provider": cfg.ai_photo_provider,
        "running_year": settings.RUNNING_YEAR,
        "academic_year": settings.ACADEMIC_YEAR,
    }


@router.get("/demo-debug-feed")
async def get_demo_debug_feed(db: AsyncSession = Depends(get_db)):
    """
    Live Developer Process & Architecture Feed for public + all roles when Portal Mode is DEMO
    and Admin has turned ON the Master Debug Mode toggle.
    """
    settings = get_settings()
    cfg = (await db.execute(select(PortalBrandingConfig).where(PortalBrandingConfig.id == 1))).scalar_one_or_none()
    portal_mode = cfg.portal_mode if cfg else "DEMO"
    demo_debug_enabled = bool(cfg.demo_debug_enabled) if cfg else True
    public_debug_active = portal_mode == "DEMO" and demo_debug_enabled

    if not public_debug_active:
        return {
            "enabled": False,
            "portal_mode": portal_mode,
            "demo_debug_enabled": demo_debug_enabled,
            "reason": "Disabled by Admin Master Setting (Portal must be in DEMO mode with Debug Mode ON).",
            "servers": [],
            "mcp_tools": [],
            "langgraph_pipeline": {"nodes": [], "latest": None},
            "llm_slm_models": [],
            "ai_flows": [],
            "recent_executions": [],
            "recent_audit_events": [],
        }

    llms = (
        await db.execute(
            select(LLMProviderConfig)
            .where(LLMProviderConfig.is_deleted == False)  # noqa: E712
            .order_by(LLMProviderConfig.priority_order.asc(), LLMProviderConfig.id.asc())
        )
    ).scalars().all()
    flows = (
        await db.execute(select(AIFlowConfig).where(AIFlowConfig.is_deleted == False).order_by(AIFlowConfig.id.asc()))  # noqa: E712
    ).scalars().all()
    audits = (
        await db.execute(
            select(WorkflowAuditEvent)
            .where(WorkflowAuditEvent.is_deleted == False)  # noqa: E712
            .order_by(WorkflowAuditEvent.id.desc())
            .limit(15)
        )
    ).scalars().all()

    traces = get_live_execution_traces(limit=40)
    latest_lg = next((t for t in traces if t.get("langgraph_node")), None)
    otel = get_observability_status()

    return {
        "enabled": True,
        "portal_mode": portal_mode,
        "demo_debug_enabled": True,
        "demo_debug_note": (cfg.demo_debug_note if cfg else None)
        or "The main purpose of below is showing the power and flow and time etc. things as Sr. Software Developer to clients for demo",
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
        "servers": [
            {
                "name": "Angular 22 UI + Signals + Tailwind",
                "endpoint": ":6006",
                "status": "ONLINE",
                "detail": "SPA + Proxy -> FastAPI + Client WebGPU/WebLLM",
            },
            {
                "name": "FastAPI ASGI + Uvicorn",
                "endpoint": ":6007",
                "status": "ONLINE",
                "detail": "Async REST APIs, Pydantic v2, SSE & Telemetry",
            },
            {
                "name": "FastMCP Domain Server",
                "endpoint": "StudentOTRDomainServer",
                "status": "ONLINE",
                "detail": "Deterministic Jan Aadhaar, RJ District & Fee Tools",
            },
            {
                "name": "Relational + Vector DB",
                "endpoint": "PostgreSQL / pgvector" if "postgres" in settings.DATABASE_URL else "SQLite Async + Vector",
                "status": "CONNECTED",
                "detail": "HNSW/Cosine RAG Chunks + Soft-Delete Audit",
            },
            {
                "name": "Redis Cache & OTP Store",
                "endpoint": "FakeRedis Fallback" if is_using_fake_redis() else "Redis Live :6379",
                "status": "DEGRADED_FALLBACK" if is_using_fake_redis() else "ONLINE",
                "detail": "Session Tokens, Jan Aadhaar OTP TTL, SSE Pub/Sub",
            },
            {
                "name": "Local SLM Runtime (Ollama)",
                "endpoint": settings.OLLAMA_BASE_URL,
                "status": "CONFIGURED",
                "detail": f"Default SLM: {settings.DEFAULT_OLLAMA_MODEL} | OpenTelemetry: {otel['opentelemetry']['mode']}",
            },
        ],
        "mcp_tools": [
            {
                "tool": "sync_jan_aadhaar_tool",
                "code": "backend/app/mcp/server.py :: sync_jan_aadhaar_tool()",
                "purpose": "Sync Rajasthan resident family profile (Mock JSON / Live API)",
            },
            {
                "tool": "lookup_rajasthan_district",
                "code": "backend/app/mcp/server.py :: lookup_rajasthan_district()",
                "purpose": "Validate Rajasthan-only district master codes",
            },
            {
                "tool": "compute_subject_fees_tool",
                "code": "backend/app/mcp/server.py :: compute_subject_fees_tool()",
                "purpose": "Compute RJ Female Free (Rs 0) vs Theory + Practical + Late Fee",
            },
        ],
        "langgraph_pipeline": {
            "graph": "OTRWorkflowState (backend/app/agents/langgraph_flow.py)",
            "checkpointer": "MemorySaver / Postgres Checkpointer",
            "nodes": [
                "draft_init",
                "domicile_router",
                "jan_aadhaar_sync",
                "docling_surya_ocr",
                "guardrails_check",
                "vector_rag_check",
                "ready_for_edit",
                "fee_schedule_guard",
                "operator_review (HITL)",
                "enrollment_mint",
            ],
            "latest_execution": latest_lg,
        },
        "llm_slm_models": [
            {
                "id": m.id,
                "provider": m.provider,
                "model_alias": m.model_alias,
                "model_id": m.model_id,
                "is_enabled": m.is_enabled,
                "priority_order": m.priority_order,
                "max_tokens": m.max_tokens,
            }
            for m in llms
        ],
        "ai_flows": [
            {
                "flow_key": f.flow_key,
                "display_name": f.display_name,
                "engine_type": f.engine_type,
                "model_id": f.model_id,
                "is_enabled": f.is_enabled,
                "timeout_ms": f.timeout_ms,
            }
            for f in flows
        ],
        "recent_executions": traces,
        "recent_audit_events": [
            {
                "id": ev.id,
                "entity_type": ev.entity_type,
                "step_name": ev.step_name,
                "actor_type": ev.actor_type,
                "model_used": ev.model_used,
                "latency_ms": ev.latency_ms,
                "token_usage": ev.token_usage,
                "status": ev.status,
                "trace_id": ev.trace_id,
                "created_at": ev.created_at.isoformat() if ev.created_at else "",
                "payload_masked": ev.payload_masked,
            }
            for ev in audits
        ],
        "observability": {
            "otel_mode": otel["opentelemetry"]["mode"],
            "recent_spans_count": otel["opentelemetry"]["recent_spans_count"],
            "recent_spans": otel["opentelemetry"]["recent_spans"][:8],
            "langsmith_mode": otel["langsmith"]["mode"],
            "langfuse_mode": otel["langfuse"]["mode"],
        },
    }


@router.get("/notifications")
async def get_public_notifications(
    search: str | None = Query(default=None),
    category: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=6, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(PortalNotification)
        .where(
            PortalNotification.is_active == True,  # noqa: E712
            PortalNotification.is_deleted == False,  # noqa: E712
        )
        .order_by(PortalNotification.is_pinned.desc(), PortalNotification.published_at.desc(), PortalNotification.id.desc())
    )
    if category:
        stmt = stmt.where(PortalNotification.category == category.upper())

    rows = (await db.execute(stmt)).scalars().all()
    filtered = []
    for n in rows:
        if search:
            q = search.strip().lower()
            if q not in n.title.lower() and q not in n.message.lower():
                continue
        filtered.append(
            {
                "id": n.id,
                "title": n.title,
                "message": n.message,
                "category": n.category,
                "badge_text": n.badge_text,
                "is_pinned": n.is_pinned,
                "published_at": n.published_at.isoformat() if n.published_at else "",
            }
        )

    total = len(filtered)
    total_pages = max(1, (total + page_size - 1) // page_size)
    safe_page = min(page, total_pages)
    start = (safe_page - 1) * page_size
    return {
        "items": filtered[start : start + page_size],
        "total": total,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
    }
