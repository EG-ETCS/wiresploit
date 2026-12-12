FROM node:20-slim AS frontend-build
WORKDIR /app
COPY core/frontend/package.json core/frontend/package-lock.json ./
RUN npm ci
COPY core/frontend/ ./
RUN npm run build

FROM nginx:alpine AS frontend
RUN rm /etc/nginx/conf.d/default.conf
COPY docker/nginx.conf /etc/nginx/conf.d/wiresploit.conf
COPY --from=frontend-build /app/dist /usr/share/nginx/html

FROM python:3.12-slim AS backend
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY core/backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY core/backend/app ./app
COPY core/backend/tools/fluent-bit/es-pipeline.json ./es-pipeline.json
COPY docker/prepare_elasticsearch.py ./prepare_elasticsearch.py
CMD ["sh", "-c", "python prepare_elasticsearch.py && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3"]

FROM cr.fluentbit.io/fluent/fluent-bit:latest AS fluent-bit
COPY docker/fluent-bit.conf /fluent-bit/etc/fluent-bit.conf
CMD ["/fluent-bit/bin/fluent-bit", "-c", "/fluent-bit/etc/fluent-bit.conf"]
