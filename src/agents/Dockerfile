FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY src/shared /opt/shared
RUN pip install --no-cache-dir /opt/shared
COPY src/agents/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config ./config
COPY src/agents/afn_agents ./afn_agents
RUN useradd --uid 10001 --create-home afn && chown -R afn /app
USER afn
ENV AFN_PRICES=/app/config/prices.json
EXPOSE 8000
CMD ["uvicorn", "afn_agents.main:app", "--host", "0.0.0.0", "--port", "8000"]
