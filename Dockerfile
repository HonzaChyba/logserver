FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

COPY pyproject.toml .
# Install dependencies, caching them to speed up builds
RUN pip install --no-cache-dir build && \
    pip install --no-cache-dir .

COPY src/ src/
# COPY migrations/ migrations/
# COPY alembic.ini .

# The command to run the application
CMD uvicorn src.logserver.main:app --host 0.0.0.0 --port ${FASTAPI_PORT:-8089}
