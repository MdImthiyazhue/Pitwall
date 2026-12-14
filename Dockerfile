# Pitwall: one container serving the API and the web app.
#   docker build -t pitwall .
#   docker run -p 8000:8000 -v pitwall-data:/app/cache pitwall

# ---- 1. build the React front end
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- 2. Python runtime
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
    PITWALL_DATA_DIR=/app/cache PITWALL_WEB_DIR=/app/web/dist
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Application code, plus any pre-downloaded data in cache/ (see .dockerignore). Without a cache the
# app downloads sessions on first use, so the image also builds from a plain git checkout.
COPY . .
COPY --from=web /web/dist ./web/dist
RUN useradd --create-home --uid 10001 pitwall && mkdir -p /app/cache && chown -R pitwall /app
USER pitwall
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
# One worker keeps memory low (~300 MB); requests run in its thread pool.
CMD ["sh", "-c", "uvicorn pitwall.api:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
