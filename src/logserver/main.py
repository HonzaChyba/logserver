from fastapi import FastAPI
from .routes import logs, health

app = FastAPI(
    title="Unified Logging Server",
    description="A centralized structured logging system.",
    version="0.1.0"
)

app.include_router(health.router)
app.include_router(logs.router)

@app.get("/")
async def root():
    return {"message": "Welcome to the Unified Logging Server. See /docs for the API documentation."}
