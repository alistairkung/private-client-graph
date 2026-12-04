FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim@sha256:4f5d923c9dcea037f57bda425dd209f3ec643da2f0b74227f68d09dab0b3bb36

RUN apt-get update && apt-get install -y --no-install-recommends git npm \
    && npm install --global opencode-ai@1.19.6 \
    && groupadd --gid 10001 candidate && useradd --uid 10001 --gid 10001 candidate \
    && rm -rf /var/lib/apt/lists/* /root/.npm

WORKDIR /opt/dependencies
COPY pyproject.toml uv.lock ./
RUN UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --locked --no-install-project --no-cache

ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_NO_SYNC=1 UV_OFFLINE=1 \
    PATH=/opt/venv/bin:${PATH} HOME=/tmp/rsi-home PYTHONDONTWRITEBYTECODE=1 \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_DEFAULT_PLUGINS=1 \
    OPENCODE_DISABLE_LSP=1 OPENCODE_DISABLE_MODELS_FETCH=1

USER 10001:10001
WORKDIR /work
