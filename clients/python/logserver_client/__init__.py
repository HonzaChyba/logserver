"""
logserver-client: Python logging handler for the Unified Logging Server.

Usage:
    import logging
    from logserver_client import LogServerHandler

    handler = LogServerHandler(
        url="http://localhost:8089",
        project="my-app",
        program_version="1.2.0",
    )
    logging.getLogger().addHandler(handler)
    logging.info("Application started")
"""

from .handler import LogServerHandler

__all__ = ["LogServerHandler"]
