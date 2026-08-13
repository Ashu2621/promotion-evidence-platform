from promotion_gateway.config import Settings
from superdocs_client import SuperDocsClient, SuperDocsMcpClient

SuperDocsProvider = SuperDocsClient | SuperDocsMcpClient


def create_provider_client(settings: Settings) -> SuperDocsProvider:
    """Build the configured backend-only SuperDocs transport."""

    key = settings.superdocs_api_key.get_secret_value().strip()
    if not key:
        raise ValueError("SuperDocs is not configured")
    if settings.superdocs_transport == "mcp":
        return SuperDocsMcpClient(
            api_key=key,
            endpoint=settings.superdocs_mcp_url,
            timeout_seconds=settings.superdocs_timeout_seconds,
        )
    return SuperDocsClient(
        api_key=key,
        base_url=settings.superdocs_base_url,
        timeout_seconds=settings.superdocs_timeout_seconds,
    )
