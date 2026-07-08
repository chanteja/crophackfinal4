# CropDoctor V15 — Backend Dockerfile
# V15 NEW FILE (was missing from V14)
#
# Build from repo root:
#   docker build -t cropdoctor:v15 -f backend/Dockerfile .
#
# V15 requirements:
#   - ffmpeg: required by pydub for MP3→WAV transcoding (Exotel audio)
#   - gunicorn: process manager

FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ffmpeg \
    gcc \
    libc-dev \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy full monorepo (backend + engines)
COPY . .

# Non-root user
RUN useradd -m -u 1000 cropdoctor && chown -R cropdoctor:cropdoctor /app
USER cropdoctor

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

# Gunicorn + uvicorn workers (4 workers = good for 4-core VM)
CMD ["gunicorn", "backend.app.main:app", \
     "-k", "uvicorn.workers.UvicornWorker", \
     "-w", "4", \
     "-b", "0.0.0.0:8000", \
     "--timeout", "30", \
     "--keep-alive", "5", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
