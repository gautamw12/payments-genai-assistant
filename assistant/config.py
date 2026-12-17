"""Settings, read from environment variables or a .env file in the project root."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:  # optional: load .env if python-dotenv is installed
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:  # pragma: no cover
    pass


@dataclass(frozen=True)
class Settings:
    mysql_host: str
    mysql_port: int
    mysql_database: str
    admin_user: str
    admin_password: str
    assistant_user: str
    assistant_password: str
    ollama_host: str
    sql_model: str
    embed_model: str
    num_ctx: int
    max_rows: int
    query_timeout_ms: int
    audit_log: Path
    policies_dir: Path
    cache_dir: Path


@lru_cache
def settings() -> Settings:
    env = os.environ.get
    return Settings(
        mysql_host=env("MYSQL_HOST", "127.0.0.1"),
        mysql_port=int(env("MYSQL_PORT", "3306")),
        mysql_database=env("MYSQL_DATABASE", "payrecon"),
        admin_user=env("MYSQL_ADMIN_USER", "root"),
        admin_password=env("MYSQL_ADMIN_PASSWORD", ""),
        assistant_user=env("ASSISTANT_DB_USER", "recon_assistant"),
        assistant_password=env("ASSISTANT_DB_PASSWORD", "change-me"),
        ollama_host=env("OLLAMA_HOST", "http://localhost:11434").rstrip("/"),
        sql_model=env("SQL_MODEL", "qwen2.5-coder:7b"),
        embed_model=env("EMBED_MODEL", "nomic-embed-text"),
        num_ctx=int(env("OLLAMA_NUM_CTX", "8192")),
        max_rows=int(env("MAX_ROWS", "200")),
        query_timeout_ms=int(env("QUERY_TIMEOUT_MS", "8000")),
        audit_log=Path(env("AUDIT_LOG", str(ROOT / "logs" / "audit.jsonl"))),
        policies_dir=Path(env("POLICIES_DIR", str(ROOT / "policies"))),
        cache_dir=Path(env("CACHE_DIR", str(ROOT / ".cache"))),
    )
