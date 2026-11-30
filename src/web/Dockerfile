FROM node:22-bookworm-slim AS console
WORKDIR /console
COPY src/web/console/package.json src/web/console/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY src/web/console/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY src/shared /opt/shared
RUN pip install --no-cache-dir /opt/shared
COPY src/web/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/web/afn_web ./afn_web
COPY --from=console /console/dist ./static
RUN useradd --uid 10001 --create-home afn
USER afn
ENV AFN_STATIC_DIR=/app/static
EXPOSE 8000
CMD ["uvicorn", "afn_web.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
