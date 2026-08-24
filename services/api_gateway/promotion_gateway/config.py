from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qs, urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_MARKERS = ("replace-with", "changeme", "example", "your-")


def _is_https(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _is_loopback(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in ("127.0.0.1", "localhost", "::1"))


def _secret_is_unsafe(value: SecretStr, *, minimum: int = 16) -> bool:
    raw = value.get_secret_value().strip()
    return len(raw) < minimum or any(marker in raw.lower() for marker in _PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    """Environment configuration. Secret values are never serialized by API routes."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "test"]
    demo_auth_enabled: bool = True
    demo_auth_secret: SecretStr = SecretStr("")
    cursor_signing_secret: SecretStr = SecretStr("")
    demo_session_ttl_seconds: int = Field(default=28_800, ge=300, le=86_400)
    session_cookie_name: str = "promotion_session"

    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""
    oidc_allowed_algorithms: list[Literal["RS256", "RS384", "RS512", "ES256"]] = ["RS256"]
    oidc_tenant_claim: str = "promotion_tenant"
    oidc_clock_skew_seconds: int = Field(default=30, ge=0, le=120)
    oidc_jwks_timeout_seconds: float = Field(default=5.0, gt=0, le=15)

    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://promotion_app:local@127.0.0.1:55432/promotion"
    )
    database_tls_required: bool = False
    database_pool_size: int = Field(default=5, ge=1, le=100)
    database_max_overflow: int = Field(default=5, ge=0, le=100)
    database_pool_timeout_seconds: float = Field(default=10, gt=0, le=60)
    database_command_timeout_seconds: float = Field(default=30, gt=0, le=300)
    kafka_bootstrap_servers: str = "127.0.0.1:9092"
    kafka_evidence_topic: str = "promotion.evidence.lifecycle.v1"
    kafka_consumer_group: str = "promotion-evidence-projection-v1"
    kafka_security_protocol: Literal["PLAINTEXT", "SSL", "SASL_SSL"] = "PLAINTEXT"
    kafka_sasl_mechanism: Literal["PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"] = "SCRAM-SHA-512"
    kafka_sasl_username: str = ""
    kafka_sasl_password: SecretStr = SecretStr("")
    kafka_outbox_batch_size: int = Field(default=100, ge=1, le=1_000)
    kafka_outbox_max_attempts: int = Field(default=10, ge=1, le=100)
    kafka_producer_queue_max_messages: int = Field(default=100_000, ge=1_000, le=1_000_000)
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: SecretStr = SecretStr("")
    qdrant_evidence_collection: str = "promotion_evidence_v1"
    minio_endpoint: str = "http://127.0.0.1:9000"
    minio_access_key: SecretStr = SecretStr("")
    minio_secret_key: SecretStr = SecretStr("")
    minio_bucket: str = "promotion-evidence"
    minio_auto_create_bucket: bool = True
    max_artifacts_per_packet: int = Field(default=20, ge=1, le=100)
    max_artifact_size_bytes: int = Field(default=26_214_400, ge=1)
    max_csv_size_bytes: int = Field(default=10_485_760, ge=1)
    evidence_chunk_size: int = Field(default=1_500, ge=256, le=8_000)
    evidence_embedding_dimensions: int = Field(default=128, ge=32, le=1_024)
    processing_max_attempts: int = Field(default=3, ge=1, le=10)
    processing_dispatch_enabled: bool = True

    superdocs_base_url: str = "https://api.superdocs.app"
    superdocs_mcp_url: str = "https://api.superdocs.app/mcp/"
    superdocs_transport: Literal["mcp", "rest"] = "mcp"
    superdocs_api_key: SecretStr = SecretStr("")
    superdocs_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    superdocs_poll_interval_seconds: float = Field(default=2.0, ge=0.5, le=30)
    superdocs_job_ttl_seconds: int = Field(default=3_300, ge=300, le=3_540)
    superdocs_max_revision_rounds: int = Field(default=10, ge=1, le=50)
    superdocs_live_tests: bool = False

    web_origin: str = "http://127.0.0.1:5173"
    word_addin_origin: str = "https://localhost:3000"
    metrics_enabled: bool = True
    metrics_bearer_token: SecretStr = SecretStr("")
    rate_limit_enabled: bool = False
    rate_limit_mutations_per_minute: int = Field(default=120, ge=10, le=10_000)

    @field_validator("oidc_issuer", "oidc_jwks_url", "web_origin", "word_addin_origin")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @model_validator(mode="after")
    def enforce_production_boundaries(self) -> "Settings":
        if self.app_env != "production":
            return self

        errors: list[str] = []
        if self.demo_auth_enabled:
            errors.append("DEMO_AUTH_ENABLED must be false")
        if _secret_is_unsafe(self.cursor_signing_secret, minimum=32):
            errors.append("CURSOR_SIGNING_SECRET must contain at least 32 safe characters")
        if not _is_https(self.web_origin):
            errors.append("WEB_ORIGIN must use HTTPS")
        if not _is_https(self.word_addin_origin):
            errors.append("WORD_ADDIN_ORIGIN must use HTTPS")
        if "*" in self.allowed_hosts or any(_is_loopback(host) for host in self.allowed_hosts):
            errors.append("ALLOWED_HOSTS must contain only explicit production hosts")
        if not self.allowed_hosts:
            errors.append("ALLOWED_HOSTS must not be empty")
        if not _is_https(self.oidc_issuer) or not _is_https(self.oidc_jwks_url):
            errors.append("OIDC_ISSUER and OIDC_JWKS_URL must use HTTPS")
        if not self.oidc_audience.strip():
            errors.append("OIDC_AUDIENCE is required")
        if not self.oidc_allowed_algorithms:
            errors.append("OIDC_ALLOWED_ALGORITHMS must not be empty")
        if not self.database_tls_required:
            errors.append("DATABASE_TLS_REQUIRED must be true")
        database_query = parse_qs(urlparse(self.database_url.get_secret_value()).query)
        if database_query.get("sslmode") != ["verify-full"]:
            errors.append("DATABASE_URL must set sslmode=verify-full")
        if _is_loopback(self.database_url.get_secret_value()):
            errors.append("DATABASE_URL must not target loopback")
        if not self.redis_url.get_secret_value().startswith("rediss://"):
            errors.append("REDIS_URL must use rediss://")
        if self.kafka_security_protocol != "SASL_SSL":
            errors.append("KAFKA_SECURITY_PROTOCOL must be SASL_SSL")
        if not self.kafka_sasl_username.strip() or _secret_is_unsafe(self.kafka_sasl_password):
            errors.append("Kafka SASL credentials are required")
        if not _is_https(self.qdrant_url) or _secret_is_unsafe(self.qdrant_api_key):
            errors.append("Qdrant HTTPS and a non-placeholder API key are required")
        if not _is_https(self.minio_endpoint):
            errors.append("MINIO_ENDPOINT must use HTTPS")
        if self.minio_auto_create_bucket:
            errors.append("MINIO_AUTO_CREATE_BUCKET must be false")
        if _secret_is_unsafe(self.minio_access_key) or _secret_is_unsafe(self.minio_secret_key):
            errors.append("object-storage credentials are required")
        superdocs_url = (
            self.superdocs_mcp_url
            if self.superdocs_transport == "mcp"
            else self.superdocs_base_url
        )
        if not _is_https(superdocs_url) or _secret_is_unsafe(self.superdocs_api_key):
            errors.append("SuperDocs HTTPS and a non-placeholder API key are required")
        if not self.metrics_enabled or _secret_is_unsafe(self.metrics_bearer_token, minimum=32):
            errors.append("protected metrics must be enabled with a 32+ character token")
        if not self.rate_limit_enabled:
            errors.append("RATE_LIMIT_ENABLED must be true")
        if errors:
            raise ValueError("Production configuration rejected: " + "; ".join(errors))
        return self

    @property
    def superdocs_configured(self) -> bool:
        return bool(self.superdocs_api_key.get_secret_value().strip())

    @property
    def client_origins(self) -> list[str]:
        origins = [self.web_origin, self.word_addin_origin]
        if self.app_env != "production":
            # The monorepo UI uses 5173 and the independently deployable review
            # console uses 5174. Keep local aliases explicit; production still
            # accepts only the configured HTTPS origin.
            origins.extend(
                (
                    "http://127.0.0.1:5173",
                    "http://localhost:5173",
                    "http://127.0.0.1:5174",
                    "http://localhost:5174",
                )
            )
        return list(dict.fromkeys(origin.rstrip("/") for origin in origins))

    @property
    def oidc_configured(self) -> bool:
        return all((self.oidc_issuer, self.oidc_audience, self.oidc_jwks_url))

    @property
    def cursor_secret(self) -> str:
        configured = self.cursor_signing_secret.get_secret_value().strip()
        return configured or self.demo_auth_secret.get_secret_value()

    @property
    def kafka_client_config(self) -> dict[str, str | int]:
        result: dict[str, str | int] = {
            "bootstrap.servers": self.kafka_bootstrap_servers,
            "security.protocol": self.kafka_security_protocol,
            "socket.timeout.ms": 10_000,
        }
        if self.kafka_security_protocol == "SASL_SSL":
            result.update(
                {
                    "sasl.mechanism": self.kafka_sasl_mechanism,
                    "sasl.username": self.kafka_sasl_username,
                    "sasl.password": self.kafka_sasl_password.get_secret_value(),
                }
            )
        return result


@lru_cache
def get_settings() -> Settings:
    return Settings()
