import datetime
import enum
from typing import Optional, Dict, Any
from sqlalchemy import BigInteger, String, DateTime, Text, Enum, Index, text
from sqlalchemy.sql import func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB

from .database import Base

class LogSeverity(str, enum.Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"

class Log(Base):
    __tablename__ = "logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    client_timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    program_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    component: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    severity: Mapped[LogSeverity] = mapped_column(Enum(LogSeverity, name="log_severity"), default=LogSeverity.INFO, nullable=False)
    log_message: Mapped[str] = mapped_column(Text, nullable=False)
    stack_trace: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_: Mapped[Optional[Dict[str, Any]]] = mapped_column("metadata", JSONB, nullable=True)

    __table_args__ = (
        Index("ix_logs_project_time", "project", text("client_timestamp DESC")),
        Index("ix_logs_session_time", "session_id", text("client_timestamp DESC")),
        Index("ix_logs_project_sev_time", "project", "severity", text("client_timestamp DESC")),
        Index("ix_logs_metadata_gin", "metadata", postgresql_using="gin"),
    )
