FROM node:24-alpine AS frontend
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DEPLOYMENT_PROFILE=render_free DEPLOYMENT_MODE=saas APP_ENVIRONMENT=production \
    FRONTEND_DIST_DIR=/app/web SEMANTIC_INDEX_DIR=/tmp/repoguard-runtime \
    EMBEDDING_PROVIDER=none RAG_PROVIDER=local EXTERNAL_AI_ENABLED=false \
    OFFLINE_DEMO_ENABLED=false SESSION_SECURE=true BETA_REGISTRATION_ENABLED=false \
    LIFECYCLE_EMAIL_ADAPTER=brevo MAX_FILES=150 MAX_FILE_BYTES=64000 \
    MAX_TOTAL_BYTES=1000000 MAX_ARCHIVE_BYTES=4000000 ANALYSIS_DEADLINE_SECONDS=90 \
    MALLOC_ARENA_MAX=2 PORT=10000
WORKDIR /app
COPY backend/requirements-free.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 repoguard \
    && useradd --uid 10001 --gid 10001 --no-create-home repoguard
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/pyproject.toml backend/alembic.ini ./
COPY --from=frontend /web/dist ./web
USER 10001:10001
EXPOSE 10000
CMD ["python", "-m", "app.cloud_start"]
