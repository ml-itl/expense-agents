FROM python:3.15-slim

COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY expense_mcp ./expense_mcp

# A new volume takes these permissions, so the user that Compose sets can write in it.
RUN mkdir -m 777 /data
USER nobody

CMD ["python", "-m", "expense_mcp.main"]
