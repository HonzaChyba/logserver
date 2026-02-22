from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text, exc

from ..database import get_db

router = APIRouter(tags=["health"])

@router.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    """Health check endpoint to verify database connectivity."""
    try:
        # Simple DB ping
        await db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except exc.OperationalError:
        raise HTTPException(status_code=503, detail={"status": "error", "database": "disconnected"})
    except Exception as e:
        raise HTTPException(status_code=500, detail={"status": "error", "message": str(e)})
