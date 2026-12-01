FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends libltdl7 libkrb5-3 libgssapi-krb5-2 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY src/shared /opt/shared
RUN pip install --no-cache-dir /opt/shared
COPY src/core/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY knowledge ./knowledge
COPY evidence ./evidence
COPY src/core/afn_core ./afn_core
RUN useradd --uid 10001 --create-home afn && chown -R afn /app
USER afn
ENV AFN_KNOWLEDGE=/app/knowledge AFN_EVIDENCE=/app/evidence AFN_SQLITE=/tmp/afn.sqlite
EXPOSE 8000
CMD ["uvicorn", "afn_core.main:app", "--host", "0.0.0.0", "--port", "8000"]
