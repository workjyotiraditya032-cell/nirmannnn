FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install --no-cache-dir uv==0.6.14

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY fixtures ./fixtures
COPY schemas ./schemas
COPY migrations ./migrations
COPY scripts ./scripts

ENV PATH="/app/.venv/bin:$PATH"

CMD ["uvicorn", "apps.api.aftershock_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
