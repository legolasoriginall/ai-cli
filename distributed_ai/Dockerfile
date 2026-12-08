# Distributed AI Network - Dockerfile
# Multi-stage build with CUDA and WebRTC support for ML inference

# Build stage
FROM python:3.11-slim as builder

WORKDIR /app

# Install system dependencies for building ML and WebRTC packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libpq-dev \
    cmake \
    pkg-config \
    libssl-dev \
    libasound2-dev \
    libpulse-dev \
    libv4l-dev \
    libx11-dev \
    libxext-dev \
    libxfixes-dev \
    libxcb-shape0-dev \
    libxcb-xfixes0-dev \
    libxcb-randr0-dev \
    libxcb-composite0-dev \
    libxcb-image0-dev \
    libxcb-keysyms1-dev \
    libxcb-icccm4-dev \
    libxcb-sync-dev \
    libxcb-xkb-dev \
    libxkbcommon-dev \
    libxkbcommon-x11-dev \
    libwayland-dev \
    libxkbregistry-dev \
    libpipewire-0.3-dev \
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

# Install runtime dependencies including WebRTC dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libgl1-mesa-glx \
    libasound2 \
    libpulse0 \
    libv4l-0 \
    libx11-6 \
    libxext6 \
    libxfixes3 \
    libxcb-shape0 \
    libxcb-xfixes0 \
    libxcb-randr0 \
    libxcb-composite0 \
    libxcb-image0 \
    libxcb-keysyms1 \
    libxcb-icccm4 \
    libxcb-sync1 \
    libxcb-xkb1 \
    libxkbcommon0 \
    libxkbcommon-x11-0 \
    libwayland-client0 \
    libxkbregistry0 \
    libpipewire-0.3-0 \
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

# Expose ports (8080=Web UI, 9000=P2P, 8084=WebRTC signaling)
EXPOSE 8080 9000 8084

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/api/status', timeout=5)" || exit 1

# Entry point
ENTRYPOINT ["python3", "-m", "distributed_ai"]