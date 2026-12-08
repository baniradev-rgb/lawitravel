# Production image for Railway. Build locally with: docker build -t lawi-api .
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements-prod.txt ./
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/* && pip install -r requirements-prod.txt
COPY lawi ./lawi
COPY scripts ./scripts
COPY sql ./sql
COPY data ./data
RUN useradd --create-home lawi && chown -R lawi /app
USER lawi
ENV PORT=8000 WEB_CONCURRENCY=2
EXPOSE 8000
# Railway injects $PORT. Schema migration runs as the pre-deploy command (railway.toml), not here.
# --forwarded-allow-ips='*': Railway's edge proxy sets X-Forwarded-For, so rate limits see the real client address.
CMD ["sh", "-c", "exec uvicorn lawi.service.app:app_factory --factory --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips='*'"]
