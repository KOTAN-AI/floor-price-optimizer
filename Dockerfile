# KOTAN.ai demo — single container: FastAPI serves the API and the built React frontend.
# Listens on $PORT (default 7860) and runs as an unprivileged user; works on any Docker host.

# ---- 1. Build the frontend -------------------------------------------------------------
FROM node:22-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. Runtime: Python backend + built frontend ------------------------------------------
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YI_STATIC_DIR=/app/static \
    YI_DATA_DIR=/tmp/kotan-data \
    YI_SEED_DEMO=true \
    YI_MAX_UPLOAD_MB=10 \
    PORT=7860

RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY --chown=app backend/app ./app
COPY --chown=app --from=frontend /build/dist ./static

USER app
EXPOSE 7860
# KOTAN_DEMO_PASSWORD is supplied by the host as a secret (never baked into the image).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
