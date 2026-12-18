from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

connect_args: dict = {}
engine_kwargs: dict = {"echo": False, "future": True}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
else:
    engine_kwargs["pool_pre_ping"] = True
    if settings.DB_SSL_REQUIRED:
        connect_args = {"ssl": "require"}

engine = create_async_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    **engine_kwargs,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


SOFT_DELETE_TABLES = [
    "st_users",
    "st_master_genders",
    "st_master_districts",
    "st_master_streams",
    "st_master_courses",
    "st_master_subjects",
    "st_form_schedules",
    "st_student_profiles",
    "st_applications",
    "st_llm_provider_configs",
    "st_seo_configs",
    "st_demo_account_entries",
    "st_workflow_audit_events",
    "st_portal_notifications",
    "st_role_definitions",
    "st_vector_knowledge_chunks",
    "st_ai_flow_configs",
    "st_validation_rule_configs",
    "st_course_document_requirements",
]


async def init_db_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        is_sqlite = settings.DATABASE_URL.startswith("sqlite")
        for tbl in SOFT_DELETE_TABLES:
            if is_sqlite:
                res = await conn.execute(text(f"PRAGMA table_info({tbl})"))
                cols = {row[1] for row in res.fetchall()}
                if "is_deleted" not in cols:
                    await conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN is_deleted BOOLEAN NOT NULL DEFAULT 0"))
                if "deleted_at" not in cols:
                    await conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN deleted_at DATETIME"))
            else:
                await conn.execute(
                    text(
                        f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE"
                    )
                )
                await conn.execute(
                    text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
                )

        # Ensure AI photo policy columns exist on st_portal_branding_configs for existing DBs
        if is_sqlite:
            res = await conn.execute(text("PRAGMA table_info(st_portal_branding_configs)"))
            bcols = {row[1] for row in res.fetchall()}
            if "ai_photo_check_enabled" not in bcols:
                await conn.execute(text("ALTER TABLE st_portal_branding_configs ADD COLUMN ai_photo_check_enabled BOOLEAN NOT NULL DEFAULT 1"))
            if "ai_photo_strict_block" not in bcols:
                await conn.execute(text("ALTER TABLE st_portal_branding_configs ADD COLUMN ai_photo_strict_block BOOLEAN NOT NULL DEFAULT 0"))
            if "ai_photo_provider" not in bcols:
                await conn.execute(text("ALTER TABLE st_portal_branding_configs ADD COLUMN ai_photo_provider VARCHAR(30) NOT NULL DEFAULT 'AUTO'"))
        else:
            await conn.execute(text("ALTER TABLE st_portal_branding_configs ADD COLUMN IF NOT EXISTS ai_photo_check_enabled BOOLEAN NOT NULL DEFAULT TRUE"))
            await conn.execute(text("ALTER TABLE st_portal_branding_configs ADD COLUMN IF NOT EXISTS ai_photo_strict_block BOOLEAN NOT NULL DEFAULT FALSE"))
            await conn.execute(text("ALTER TABLE st_portal_branding_configs ADD COLUMN IF NOT EXISTS ai_photo_provider VARCHAR(30) NOT NULL DEFAULT 'AUTO'"))

        # Ensure late-fee columns exist on st_form_schedules and st_applications
        if is_sqlite:
            res = await conn.execute(text("PRAGMA table_info(st_form_schedules)"))
            scols = {row[1] for row in res.fetchall()}
            if "normal_close_date" not in scols:
                await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN normal_close_date DATETIME"))
            if "late_fee_start_date" not in scols:
                await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN late_fee_start_date DATETIME"))
            if "late_fee_type" not in scols:
                await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN late_fee_type VARCHAR(16) NOT NULL DEFAULT 'FIXED'"))
            if "late_fee_amount" not in scols:
                await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN late_fee_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00"))
            if "apply_late_fee_to_exempt" not in scols:
                await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN apply_late_fee_to_exempt BOOLEAN NOT NULL DEFAULT 0"))

            res = await conn.execute(text("PRAGMA table_info(st_applications)"))
            acols = {row[1] for row in res.fetchall()}
            if "late_fee" not in acols:
                await conn.execute(text("ALTER TABLE st_applications ADD COLUMN late_fee NUMERIC(10, 2) NOT NULL DEFAULT 0.00"))
            if "fee_window_status" not in acols:
                await conn.execute(text("ALTER TABLE st_applications ADD COLUMN fee_window_status VARCHAR(24) NOT NULL DEFAULT 'NORMAL_WINDOW'"))
            if "submitted_profile_snapshot" not in acols:
                await conn.execute(text("ALTER TABLE st_applications ADD COLUMN submitted_profile_snapshot JSON"))
        else:
            await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN IF NOT EXISTS normal_close_date TIMESTAMPTZ"))
            await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN IF NOT EXISTS late_fee_start_date TIMESTAMPTZ"))
            await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN IF NOT EXISTS late_fee_type VARCHAR(16) NOT NULL DEFAULT 'FIXED'"))
            await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN IF NOT EXISTS late_fee_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00"))
            await conn.execute(text("ALTER TABLE st_form_schedules ADD COLUMN IF NOT EXISTS apply_late_fee_to_exempt BOOLEAN NOT NULL DEFAULT FALSE"))
            await conn.execute(text("ALTER TABLE st_applications ADD COLUMN IF NOT EXISTS late_fee NUMERIC(10, 2) NOT NULL DEFAULT 0.00"))
            await conn.execute(text("ALTER TABLE st_applications ADD COLUMN IF NOT EXISTS fee_window_status VARCHAR(24) NOT NULL DEFAULT 'NORMAL_WINDOW'"))
            await conn.execute(text("ALTER TABLE st_applications ADD COLUMN IF NOT EXISTS submitted_profile_snapshot JSON"))

        # Add portal behavior and application channel fields for existing installations.
        if is_sqlite:
            res = await conn.execute(text("PRAGMA table_info(st_portal_branding_configs)"))
            bcols = {row[1] for row in res.fetchall()}
            if "apply_ai_button_label" not in bcols:
                await conn.execute(
                    text("ALTER TABLE st_portal_branding_configs ADD COLUMN apply_ai_button_label VARCHAR(80) NOT NULL DEFAULT 'Apply with AI'")
                )
            if "demo_debug_enabled" not in bcols:
                await conn.execute(
                    text("ALTER TABLE st_portal_branding_configs ADD COLUMN demo_debug_enabled BOOLEAN NOT NULL DEFAULT 1")
                )
            if "demo_debug_note" not in bcols:
                await conn.execute(
                    text(
                        "ALTER TABLE st_portal_branding_configs ADD COLUMN demo_debug_note VARCHAR(300) NOT NULL DEFAULT 'The main purpose of below is showing the power and flow and time etc. things as Sr. Software Developer to clients for demo'"
                    )
                )
            res = await conn.execute(text("PRAGMA table_info(st_applications)"))
            acols = {row[1] for row in res.fetchall()}
            if "submission_mode" not in acols:
                await conn.execute(
                    text("ALTER TABLE st_applications ADD COLUMN submission_mode VARCHAR(8) NOT NULL DEFAULT 'SELF'")
                )
        else:
            await conn.execute(
                text("ALTER TABLE st_portal_branding_configs ADD COLUMN IF NOT EXISTS apply_ai_button_label VARCHAR(80) NOT NULL DEFAULT 'Apply with AI'")
            )
            await conn.execute(
                text("ALTER TABLE st_portal_branding_configs ADD COLUMN IF NOT EXISTS demo_debug_enabled BOOLEAN NOT NULL DEFAULT TRUE")
            )
            await conn.execute(
                text(
                    "ALTER TABLE st_portal_branding_configs ADD COLUMN IF NOT EXISTS demo_debug_note VARCHAR(300) NOT NULL DEFAULT 'The main purpose of below is showing the power and flow and time etc. things as Sr. Software Developer to clients for demo'"
                )
            )
            await conn.execute(
                text("ALTER TABLE st_applications ADD COLUMN IF NOT EXISTS submission_mode VARCHAR(8) NOT NULL DEFAULT 'SELF'")
            )
