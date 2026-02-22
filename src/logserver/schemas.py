import datetime
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field, root_validator, ConfigDict
from .models import LogSeverity

class LogEntry(BaseModel):
    project: str = Field(..., max_length=128, description="Project or application identifier")
    session_id: str = Field(..., max_length=128, description="Session or execution identifier")
    client_timestamp: datetime.datetime = Field(..., description="ISO 8601 timestamp of when the log was generated on the client")
    program_version: Optional[str] = Field(None, max_length=64, description="Version of the application/program")
    component: Optional[str] = Field(None, max_length=128, description="Component, module, or context of the log")
    severity: LogSeverity = Field(default=LogSeverity.INFO, description="Severity level of the log")
    log_message: str = Field(..., max_length=10000, description="The log message contents")
    stack_trace: Optional[str] = Field(None, max_length=20000, description="Optional stack trace or exception string")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Optional custom JSON/dict metadata elements")

class LogEntryBatch(BaseModel):
    entries: List[LogEntry] = Field(..., description="A list of LogEntry objects")

class LogResponse(LogEntry):
    id: int = Field(..., description="Unique generated ID for the log entry")
    received_at: datetime.datetime = Field(..., description="ISO 8601 timestamp of when the server received the log")

    model_config = ConfigDict(from_attributes=True)

class LogQueryParams(BaseModel):
    project: Optional[str] = None
    session_id: Optional[str] = None
    severity: Optional[LogSeverity] = None
    since: Optional[datetime.datetime] = Field(None, description="Filter logs generated after this timestamp")
    until: Optional[datetime.datetime] = Field(None, description="Filter logs generated before this timestamp")
    limit: int = Field(100, ge=1, le=1000)
    offset: int = Field(0, ge=0)
