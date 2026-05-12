FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml uv.lock* ./
RUN pip install --no-cache-dir uv && uv sync --group dev --frozen

COPY backend ./backend
COPY configs ./configs
COPY evals ./evals
COPY fixtures ./fixtures

ENV PYTHONPATH=/app/backend
ENV PATH="/app/.venv/bin:${PATH}"
CMD ["uvicorn", "agentforge.main:app", "--host", "0.0.0.0", "--port", "8000"]
