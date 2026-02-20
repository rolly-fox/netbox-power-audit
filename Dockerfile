# Multi-stage: build + test, then runtime
# Python 3.10 for compatibility
ARG PY=3.10
FROM python:${PY}-slim as builder

WORKDIR /build

# Build deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install deps for CLI (no PySide6 in image for headless)
COPY requirements.txt .
RUN pip install --no-cache-dir --user requests "truststore>=0.8.0" pytest

# Copy app and tests
COPY netbox_export_core.py power_audit_cli.py ./
COPY tests/ ./tests/

# Unit tests (stage 1)
RUN python -m pytest tests/ -v --tb=short

# --- Stage 2: runtime
FROM python:${PY}-slim as runtime

WORKDIR /workspace

# Runtime deps only
RUN pip install --no-cache-dir requests "truststore>=0.8.0"

COPY --from=builder /build/netbox_export_core.py /workspace/
COPY --from=builder /build/power_audit_cli.py /workspace/

ENV POWER_AUDIT_OUTPUT_DIR=/mnt/data
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "/workspace/power_audit_cli.py"]
CMD ["--help"]
