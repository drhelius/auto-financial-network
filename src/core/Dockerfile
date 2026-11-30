FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# mssql-python's bundled ODBC driver links libltdl, libkrb5 and libgssapi_krb5.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libltdl7 libkrb5-3 libgssapi-krb5-2 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY src/shared /opt/shared
RUN pip install --no-cache-dir /opt/shared
COPY src/core/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY knowledge ./knowledge
COPY runs ./runs
COPY src/core/afn_core ./afn_core
RUN useradd --uid 10001 --create-home afn && chown afn /app
USER afn
ENV AFN_KNOWLEDGE_DIR=/app/knowledge AFN_RUNS_DIR=/app/runs
EXPOSE 8000
CMD ["uvicorn", "afn_core.main:app", "--host", "0.0.0.0", "--port", "8000"]
