"""
LogServerHandler — a Python logging.Handler for the Unified Logging Server.

Features:
  • Dual output: console (stderr) AND HTTP POST to the log server.
  • Fire-and-forget: a background daemon thread drains a queue and sends
    batches via POST /logs/batch — never blocks the host application.
  • Graceful degradation: if the server is unreachable the handler emits a
    one-time warning to stderr and continues logging to console only.
  • Batch support: entries accumulate in the queue and are flushed when the
    buffer reaches `batch_size` OR every `flush_interval` seconds.
  • Automatic session_id generation if not provided.
"""

from __future__ import annotations

import atexit
import datetime
import logging
import queue
import sys
import threading
import traceback
import uuid
from typing import Any, Dict, Optional

import urllib.request
import urllib.error
import json


class LogServerHandler(logging.Handler):
    """Sends log records to the Unified Logging Server while also printing
    them on the console (stderr).

    Parameters
    ----------
    url : str
        Base URL of the log server (e.g. ``http://localhost:8089``).
    project : str
        Project identifier sent with every log entry.
    session_id : str | None
        Optional session identifier.  Auto-generated (UUID4) when omitted.
    program_version : str | None
        Version string of the host application.
    component : str | None
        Default component name.  Can be overridden per-record via
        ``extra={"component": "..."}`` on the logging call.
    min_level : int
        Minimum level for *server* delivery.  Console always uses the
        handler's own ``level``.  Defaults to ``logging.DEBUG``.
    batch_size : int
        Number of entries to accumulate before flushing (default 50).
    flush_interval : float
        Maximum seconds between automatic flushes (default 5.0).
    console_format : str | None
        Optional format string for console output.  When ``None`` a
        sensible default is used.
    """

    def __init__(
        self,
        url: str,
        project: str,
        session_id: Optional[str] = None,
        program_version: Optional[str] = None,
        component: Optional[str] = None,
        min_level: int = logging.DEBUG,
        batch_size: int = 50,
        flush_interval: float = 5.0,
        console_format: Optional[str] = None,
        level: int = logging.NOTSET,
    ) -> None:
        super().__init__(level)

        self.url = url.rstrip("/")
        self.project = project
        self.session_id = session_id or str(uuid.uuid4())
        self.program_version = program_version
        self.default_component = component
        self.min_level = min_level
        self.batch_size = batch_size
        self.flush_interval = flush_interval

        # Console handler  ──────────────────────────────────────────
        self._console = logging.StreamHandler(sys.stderr)
        fmt = console_format or "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s"
        self._console.setFormatter(logging.Formatter(fmt))

        # Queue + worker  ──────────────────────────────────────────
        self._queue: queue.Queue[Optional[Dict[str, Any]]] = queue.Queue()
        self._warned = False          # one-time warning flag
        self._shutdown = False

        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

        print(f"[logserver-client] Session started: {self.session_id}", file=sys.stderr)

        atexit.register(self.close)

    # ── logging.Handler interface ───────────────────────────────

    def emit(self, record: logging.LogRecord) -> None:
        """Process a log record: always write to console, queue for server."""
        # Console output (unconditional)
        try:
            self._console.emit(record)
        except Exception:  # pragma: no cover
            self.handleError(record)

        # Server delivery (respects min_level)
        if record.levelno < self.min_level:
            return

        entry = self._record_to_entry(record)
        try:
            self._queue.put_nowait(entry)
        except queue.Full:  # pragma: no cover – safety net
            pass

    def close(self) -> None:
        """Flush remaining entries and stop the background thread."""
        if self._shutdown:
            return
        self._shutdown = True
        # Sentinel to unblock the worker
        self._queue.put(None)
        self._worker.join(timeout=10)
        print(f"[logserver-client] Session ended: {self.session_id}", file=sys.stderr)
        super().close()

    # ── Internal helpers ────────────────────────────────────────

    _LEVEL_MAP: Dict[int, str] = {
        logging.DEBUG: "DEBUG",
        logging.INFO: "INFO",
        logging.WARNING: "WARNING",
        logging.ERROR: "ERROR",
        logging.CRITICAL: "CRITICAL",
    }

    def _record_to_entry(self, record: logging.LogRecord) -> Dict[str, Any]:
        severity = self._LEVEL_MAP.get(record.levelno, "INFO")
        component = getattr(record, "component", None) or self.default_component

        entry: Dict[str, Any] = {
            "project": self.project,
            "session_id": self.session_id,
            "client_timestamp": datetime.datetime.fromtimestamp(
                record.created, tz=datetime.timezone.utc
            ).isoformat(),
            "severity": severity,
            "log_message": self.format(record) if self.formatter else record.getMessage(),
        }
        if self.program_version:
            entry["program_version"] = self.program_version
        if component:
            entry["component"] = component

        # Attach stack trace for ERROR / CRITICAL when exc_info is present
        if record.exc_info and record.exc_info[0] is not None:
            entry["stack_trace"] = "".join(traceback.format_exception(*record.exc_info))

        # Collect extra metadata
        meta = getattr(record, "metadata", None)
        if isinstance(meta, dict):
            entry["metadata"] = meta

        return entry

    # ── Background worker ───────────────────────────────────────

    def _run(self) -> None:
        """Drain the queue and POST batches to the server."""
        buffer: list[Dict[str, Any]] = []

        while True:
            # Block with a timeout so we auto-flush periodically
            try:
                item = self._queue.get(timeout=self.flush_interval)
            except queue.Empty:
                if buffer:
                    self._flush(buffer)
                    buffer = []
                continue

            if item is None:
                # Shutdown sentinel
                if buffer:
                    self._flush(buffer)
                break

            buffer.append(item)

            if len(buffer) >= self.batch_size:
                self._flush(buffer)
                buffer = []

    def _flush(self, buffer: list[Dict[str, Any]]) -> None:
        """Send a batch of entries to POST /logs/batch."""
        payload = json.dumps({"entries": buffer}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.url}/logs/batch",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as exc:
            if not self._warned:
                self._warned = True
                print(
                    f"[logserver-client] WARNING: could not reach log server "
                    f"at {self.url}: {exc}. Falling back to console-only.",
                    file=sys.stderr,
                )
