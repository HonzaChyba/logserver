from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, exc, func
import typing
import datetime

from .. import schemas, models
from ..database import get_db

router = APIRouter(prefix="/logs", tags=["logs"])

def format_log(db_log: models.Log) -> dict:
    return {
        "id": db_log.id,
        "project": db_log.project,
        "session_id": db_log.session_id,
        "client_timestamp": db_log.client_timestamp,
        "received_at": db_log.received_at,
        "program_version": db_log.program_version,
        "component": db_log.component,
        "severity": db_log.severity,
        "log_message": db_log.log_message,
        "stack_trace": db_log.stack_trace,
        "metadata": db_log.metadata_
    }

@router.post("", response_model=schemas.LogResponse, status_code=status.HTTP_201_CREATED)
async def create_log(log: schemas.LogEntry, db: AsyncSession = Depends(get_db)):
    db_log = models.Log(
        project=log.project,
        session_id=log.session_id,
        client_timestamp=log.client_timestamp,
        program_version=log.program_version,
        component=log.component,
        severity=log.severity,
        log_message=log.log_message,
        stack_trace=log.stack_trace,
        metadata_=log.metadata
    )
    
    try:
        db.add(db_log)
        await db.commit()
        await db.refresh(db_log)
        return format_log(db_log)
    except exc.OperationalError:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Database connection failed")
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/batch", response_model=typing.List[schemas.LogResponse], status_code=status.HTTP_201_CREATED)
async def create_logs_batch(batch: schemas.LogEntryBatch, db: AsyncSession = Depends(get_db)):
    db_logs = [
        models.Log(
            project=log.project,
            session_id=log.session_id,
            client_timestamp=log.client_timestamp,
            program_version=log.program_version,
            component=log.component,
            severity=log.severity,
            log_message=log.log_message,
            stack_trace=log.stack_trace,
            metadata_=log.metadata
        ) for log in batch.entries
    ]
    
    try:
        db.add_all(db_logs)
        await db.commit()
        for log in db_logs:
            await db.refresh(log)
        return [format_log(log) for log in db_logs]
    except exc.OperationalError:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Database connection failed")
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@router.get("", response_model=typing.List[schemas.LogResponse])
async def get_logs(
    project: typing.Optional[str] = Query(None),
    session_id: typing.Optional[str] = Query(None),
    severity: typing.Optional[models.LogSeverity] = Query(None),
    since: typing.Optional[str] = Query(None, description="ISO 8601 string"),
    until: typing.Optional[str] = Query(None, description="ISO 8601 string"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db)
):
    try:
        query = select(models.Log)
        
        if project:
            query = query.where(models.Log.project == project)
        if session_id:
            query = query.where(models.Log.session_id == session_id)
        if severity:
            query = query.where(models.Log.severity == severity)
        if since:
            since_dt = datetime.datetime.fromisoformat(since.replace(" ", "+"))
            query = query.where(models.Log.client_timestamp >= since_dt)
        if until:
            until_dt = datetime.datetime.fromisoformat(until.replace(" ", "+"))
            query = query.where(models.Log.client_timestamp <= until_dt)
            
        # Default sort by client_timestamp desc
        query = query.order_by(models.Log.client_timestamp.desc())
        
        query = query.limit(limit).offset(offset)
        
        result = await db.execute(query)
        logs = result.scalars().all()
        return [format_log(log) for log in logs]
    except exc.OperationalError:
        raise HTTPException(status_code=503, detail="Database connection failed")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("")
async def delete_logs(
    project: typing.Optional[str] = Query(None, description="Delete logs for this project"),
    before: typing.Optional[str] = Query(None, description="Delete logs with client_timestamp before this ISO 8601 datetime"),
    session_id: typing.Optional[str] = Query(None, description="Delete logs for this session"),
    db: AsyncSession = Depends(get_db),
):
    """Delete logs matching the given filters.

    At least one filter parameter must be provided to prevent accidental
    deletion of all logs.
    """
    if not any([project, before, session_id]):
        raise HTTPException(
            status_code=400,
            detail="At least one filter parameter (project, before, session_id) must be provided.",
        )

    try:
        stmt = delete(models.Log)

        if project:
            stmt = stmt.where(models.Log.project == project)
        if session_id:
            stmt = stmt.where(models.Log.session_id == session_id)
        if before:
            before_dt = datetime.datetime.fromisoformat(before.replace(" ", "+"))
            stmt = stmt.where(models.Log.client_timestamp < before_dt)

        result = await db.execute(stmt)
        await db.commit()
        return {"deleted": result.rowcount}
    except exc.OperationalError:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Database connection failed")
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=422, detail=f"Invalid datetime format: {e}")
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=str(e))
