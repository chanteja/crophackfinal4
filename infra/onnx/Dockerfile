FROM python:3.11-slim

LABEL maintainer="CropDoctor V17"
LABEL description="Self-hosted PlantVillage ONNX disease inference service"

WORKDIR /app

# System deps for ONNX + Pillow
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps
COPY infra/onnx/requirements.txt /tmp/onnx_requirements.txt
RUN pip install --no-cache-dir -r /tmp/onnx_requirements.txt

# Copy inference engine
COPY engines/vision/onnx_engine.py /app/engines/vision/onnx_engine.py
COPY infra/onnx/server.py /app/server.py

# Model directory (mounted as Docker volume in production)
RUN mkdir -p /app/models

EXPOSE 8001

HEALTHCHECK --interval=20s --timeout=10s --retries=3 \
  CMD curl -f http://localhost:8001/health || exit 1

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "2"]
