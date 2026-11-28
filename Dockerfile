# NEXUS: safety-first Linux system intelligence and automation platform.
# Multi-stage build: slim runtime image with only the web console.

FROM python:3.13-slim AS builder

WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY src/ src/
RUN python -m pip install --upgrade build && python -m build --wheel

FROM python:3.13-slim

LABEL org.opencontainers.image.title="NEXUS"
LABEL org.opencontainers.image.description="Safety-first Linux system intelligence and automation platform"
LABEL org.opencontainers.image.source="https://github.com/M0rphy2020/nexus"

WORKDIR /app
COPY --from=builder /build/dist/*.whl .
RUN python -m pip install --no-cache-dir *.whl PySide6==6.7.1 && rm -f *.whl

# Run as an unprivileged user.
RUN useradd --create-home --shell /bin/bash nexus
USER nexus

EXPOSE 8791
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import http.client; http.client.HTTPConnection('127.0.0.1', 8791, timeout=3).request('GET', '/api/health')"

CMD ["python", "-m", "nexus.server.app"]