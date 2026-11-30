import logging
import os

_configured = False


def setup_telemetry(service: str) -> None:
    """Structured logs to stdout and, when configured, OpenTelemetry export to Application Insights."""
    global _configured
    if _configured:
        return
    _configured = True
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format='{"ts":"%(asctime)s","level":"%(levelname)s","service":"' + service + '","logger":"%(name)s","msg":%(message)r}',
    )
    logging.getLogger("azure").setLevel(logging.WARNING)
    if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        os.environ.setdefault("OTEL_SERVICE_NAME", f"afn-{service}")
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(logger_name="afn")
