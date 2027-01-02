FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
COPY --from=ghcr.io/astral-sh/uv:0.9@sha256:538e0b39736e7feae937a65983e49d2ab75e1559d35041f9878b7b7e51de91e4 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group observe --group mcp

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
RUN useradd --uid 10001 --no-create-home carma
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY --chown=root:root main.py app.py dealer.py style.css models.toml *.csv enriched_dataset.json recalls.json photos.json ./
COPY --chown=root:root assistant assistant
COPY --chown=root:root static static
COPY --chown=root:root .streamlit .streamlit
COPY --chown=root:root serving/models.container.toml serving/models.container.toml
COPY --chown=root:root training/reader.gguf training/reader.gguf
ARG RELEASE=dev
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 CARMA_RELEASE=$RELEASE HOME=/tmp \
    CARMA_MODELS=/app/serving/models.container.toml STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
USER carma
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
