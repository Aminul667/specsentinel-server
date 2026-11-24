FROM python:3.13-slim AS app

COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Fonts for PDF exports (DejaVu covers Greek such as θ, η, ω; see app/modules/exports/pdf.py)
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-dejavu-extra \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies first (cached unless the lock file changes)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Then the application
COPY . .
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    FORWARDED_ALLOW_IPS=127.0.0.1

RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

# Run migrations separately (e.g. a release step): `alembic upgrade head`
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\""]
