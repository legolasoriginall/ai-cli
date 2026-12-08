# Distributed AI Network - Dockerfile
# Multi-stage build with CUDA support for ML inference

# Build stage
FROM python:3.11-slim as builder

WORKDIR /app

# Install system dependencies for building ML packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libpq-dev \
    cmake \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Production stage with CUDA support
FROM nvidia/cuda:12.2-runtime-ubuntu22.04 as production

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libgl1-mesa-glx \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Create non-root user
RUN groupadd -r distributed-ai && useradd -r -g distributed-ai distributed-ai
USER distributed-ai

# Copy application code
COPY --chown=distributed-ai:distributed-ai . .

# Create model directory
RUN mkdir -p /models /data

# Expose ports
EXPOSE 8080 9000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/api/status', timeout=5)" || exit 1

# Entry point
ENTRYPOINT ["python3", "-m", "distributed_ai"]