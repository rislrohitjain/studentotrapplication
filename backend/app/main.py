from __future__ import annotations

from contextlib import asynccontextmanager
import time
import uuid

import jwt
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from sqlalchemy import select

from app.api.v1 import admin, applications, auth, masters, operator, otr, rag, storage
from app.core.config import get_settings
from app.core.redis_client import close_redis, configure_redis_runtime, get_redis, is_using_fake_redis, parse_redis_url_fields
from app.core.security import mask_sensitive_value
from app.db.models import RedisCacheConfig
from app.db.seed import seed_database
from app.db.session import AsyncSessionLocal, init_db_schema
from app.services.observability import (
    get_current_otel_trace_id,
    instrument_fastapi_app,
    record_live_execution_step,
    resolve_code_metadata,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db_schema()
    async with AsyncSessionLocal() as db:
        await seed_database(db)
        redis_cfg = (await db.execute(select(RedisCacheConfig).where(RedisCacheConfig.id == 1))).scalar_one_or_none()
        if redis_cfg is not None:
            env_redis = parse_redis_url_fields(settings.REDIS_URL or settings.KV_URL)
            if redis_cfg.host in ("127.0.0.1", "localhost") and env_redis["host"] not in ("127.0.0.1", "localhost"):
                # Auto-sync freshly attached cloud Redis (e.g. Upstash via Vercel Marketplace) over default localhost row
                redis_cfg.host = env_redis["host"]
                redis_cfg.port = env_redis["port"]
                redis_cfg.db_index = env_redis["db_index"]
                redis_cfg.username = env_redis["username"] or None
                redis_cfg.password_value = env_redis["password"]
                redis_cfg.password_masked = mask_sensitive_value(env_redis["password"], keep_last=2) if env_redis["password"] else ""
                redis_cfg.use_tls = env_redis["use_tls"]
                await db.commit()
            configure_redis_runtime(
                {
                    "mode": redis_cfg.mode,
                    "host": redis_cfg.host,
                    "port": redis_cfg.port,
                    "db_index": redis_cfg.db_index,
                    "username": redis_cfg.username or "",
                    "password": redis_cfg.password_value or "",
                    "use_tls": redis_cfg.use_tls,
                    "key_prefix": redis_cfg.key_prefix,
                    "default_ttl_seconds": redis_cfg.default_ttl_seconds,
                    "session_ttl_seconds": redis_cfg.session_ttl_seconds,
                    "connect_timeout_ms": redis_cfg.connect_timeout_ms,
                    "socket_timeout_ms": redis_cfg.socket_timeout_ms,
                    "max_connections": redis_cfg.max_connections,
                    "is_enabled": redis_cfg.is_enabled,
                }
            )
    await get_redis()
    yield
    await close_redis()


app = FastAPI(
    title=f"{settings.APP_NAME} — {settings.APP_OWNER}",
    description=f"{settings.LEARNING_DISCLAIMER} Owner: {settings.APP_OWNER}",
    version="1.0.0",
    lifespan=lifespan,
)
instrument_fastapi_app(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=r"^https?://(192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.\d+\.\d+\.\d+|localhost|127\.0\.0\.1)(:\d+)?$|^https://[a-zA-Z0-9-]+\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Process-Time-Ms", "X-Trace-Id", "X-Server-Runtime", "X-Redis-Mode", "X-DB-Backend"],
)


@app.middleware("http")
async def live_architecture_telemetry_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    path = request.url.path
    actor_role = "public"
    auth_hdr = request.headers.get("authorization", "")
    if auth_hdr.startswith("Bearer "):
        try:
            payload = jwt.decode(auth_hdr[7:].strip(), settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
            actor_role = str(payload.get("role") or "public")
        except Exception:
            actor_role = "public"

    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    trace_id = get_current_otel_trace_id() or f"tr-{uuid.uuid4().hex[:12]}"
    redis_mode = "FakeRedis Fallback" if is_using_fake_redis() else "Redis Live"
    db_backend = "postgres" if "postgres" in settings.DATABASE_URL else "sqlite"

    response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
    response.headers["X-Trace-Id"] = trace_id
    response.headers["X-Server-Runtime"] = "FastAPI/Uvicorn"
    response.headers["X-Redis-Mode"] = redis_mode
    response.headers["X-DB-Backend"] = db_backend

    # Record live execution traces for API requests (skip polling the debug feed itself)
    if path.startswith("/api/") and not path.startswith("/api/v1/masters/demo-debug-feed"):
        meta = resolve_code_metadata(request.method, path)
        record_live_execution_step(
            category=meta["category"],
            title=meta["title"],
            method=request.method,
            path=path,
            status_code=response.status_code,
            latency_ms=elapsed_ms,
            actor_role=actor_role,
            trace_id=trace_id,
            code_ref=meta["code_ref"],
            layers=meta["layers"],
            mcp_tool=meta.get("mcp_tool"),
            langgraph_node=meta.get("langgraph_node"),
            ai_engine=meta.get("ai_engine"),
            summary={"query": dict(request.query_params), "status": response.status_code},
            snippet=meta.get("snippet"),
        )
    return response

app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(masters.router, prefix=settings.API_V1_PREFIX)
app.include_router(storage.router, prefix=settings.API_V1_PREFIX)
app.include_router(otr.router, prefix=settings.API_V1_PREFIX)
app.include_router(applications.router, prefix=settings.API_V1_PREFIX)
app.include_router(operator.router, prefix=settings.API_V1_PREFIX)
app.include_router(admin.router, prefix=settings.API_V1_PREFIX)
app.include_router(rag.router, prefix=settings.API_V1_PREFIX)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "owner": settings.APP_OWNER,
        "disclaimer": settings.LEARNING_DISCLAIMER,
        "running_year": settings.RUNNING_YEAR,
        "academic_year": settings.ACADEMIC_YEAR,
        "redis_mode": "FakeRedis Fallback" if is_using_fake_redis() else "Redis Live",
        "database_backend": "postgres" if "postgres" in settings.DATABASE_URL else "sqlite",
        "ai_mode": "huggingface-cloud" if settings.huggingface_enabled else "local-ollama",
        "local_ai_only": not settings.huggingface_enabled,
    }
