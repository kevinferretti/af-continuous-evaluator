from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def database_url() -> str:
    if os.getenv("AGENTFORGE_ENV") == "deployed" and "DATABASE_URL" not in os.environ:
        raise RuntimeError("DATABASE_URL is required for deployed AgentForge")
    return os.getenv("DATABASE_URL", "sqlite+pysqlite:///./agentforge-local.db")


engine = create_engine(database_url(), future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
