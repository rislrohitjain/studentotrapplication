from sqlalchemy.engine import make_url

from app.core.config import Settings


def test_postgres_url_escapes_password_and_uses_configured_database() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="",
        DB_TYPE="postgres",
        DB_HOST="localhost",
        DB_PORT=5432,
        DB_USER="postgres",
        DB_PASSWORD="a@b/c",
        DB_NAME="student_otr_portal_ai",
    )

    url = make_url(settings.DATABASE_URL)
    assert url.drivername == "postgresql+asyncpg"
    assert url.host == "localhost"
    assert url.database == "student_otr_portal_ai"
    assert url.password == "a@b/c"


def test_explicit_database_url_overrides_connection_fields() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite+aiosqlite:///./override.db",
        DB_TYPE="postgres",
    )

    assert settings.DATABASE_URL == "sqlite+aiosqlite:///./override.db"


def test_sqlite_remains_the_default_database() -> None:
    settings = Settings(_env_file=None, DATABASE_URL="", DB_TYPE="sqlite")

    assert settings.DATABASE_URL == "sqlite+aiosqlite:///./student_otr_local.db"


def test_neon_postgres_url_normalizes_driver_and_ssl() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql://neondb_owner:secret@ep-demo-pooler.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
    )

    assert settings.DATABASE_URL == "postgresql+asyncpg://neondb_owner:secret@ep-demo-pooler.aws.neon.tech/neondb"
    assert settings.DB_SSL_REQUIRED is True


def test_aiven_postgres_url_normalizes_driver_and_ssl() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgres://avnadmin:secret@pg-220ae514-rislrohitjain-94e5.e.aivencloud.com:18902/defaultdb?sslmode=require",
    )

    assert (
        settings.DATABASE_URL
        == "postgresql+asyncpg://avnadmin:secret@pg-220ae514-rislrohitjain-94e5.e.aivencloud.com:18902/defaultdb"
    )
    assert settings.DB_SSL_REQUIRED is True


def test_all_tables_use_st_prefix() -> None:
    from app.db import models  # noqa: F401
    from app.db.session import Base

    table_names = list(Base.metadata.tables.keys())
    assert len(table_names) >= 25
    assert all(name.startswith("st_") for name in table_names), [n for n in table_names if not n.startswith("st_")]


def test_upstash_kv_url_and_tls_normalization() -> None:
    from app.core.redis_client import parse_redis_url_fields

    s_kv = Settings(_env_file=None, KV_URL="redis://default:upstash_tok@eu1-demo.upstash.io:6379")
    assert s_kv.REDIS_URL == "rediss://default:upstash_tok@eu1-demo.upstash.io:6379"

    parsed = parse_redis_url_fields(s_kv.REDIS_URL)
    assert parsed["host"] == "eu1-demo.upstash.io"
    assert parsed["port"] == 6379
    assert parsed["db_index"] == 0
    assert parsed["username"] == "default"
    assert parsed["password"] == "upstash_tok"
    assert parsed["use_tls"] is True


def test_huggingface_enabled_flag() -> None:
    s_off = Settings(_env_file=None, HUGGINGFACE_API_KEY="", ALLOW_HUGGINGFACE_CLOUD=False)
    assert s_off.huggingface_enabled is False

    s_on = Settings(_env_file=None, HUGGINGFACE_API_KEY="hf_demo_token", ALLOW_HUGGINGFACE_CLOUD=False)
    assert s_on.huggingface_enabled is True
