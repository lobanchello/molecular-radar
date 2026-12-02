# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.12.15 AS uv
FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md .python-version ./
RUN uv sync --locked --no-dev --no-install-project --python /usr/local/bin/python
COPY src ./src
RUN uv sync --locked --no-dev --python /usr/local/bin/python

FROM python:3.12-slim-bookworm AS runtime
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN groupadd --gid 10001 radar && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin radar
WORKDIR /app
COPY --from=build /app /app
COPY scripts ./scripts
COPY docker ./docker
USER 10001:10001
EXPOSE 8001
CMD ["uvicorn", "radar_ai.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
