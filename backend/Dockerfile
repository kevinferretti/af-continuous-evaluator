FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml uv.lock* ./
RUN pip install --no-cache-dir uv && uv sync --no-dev --frozen
RUN ./.venv/bin/python -m playwright install --with-deps chromium

COPY alembic.ini ./alembic.ini
COPY backend ./backend
COPY configs ./configs
COPY evals ./evals
COPY fixtures ./fixtures

ENV PYTHONPATH=/app/backend
ENV PATH="/app/.venv/bin:${PATH}"
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn agentforge.main:app --host 0.0.0.0 --port 8000"]
