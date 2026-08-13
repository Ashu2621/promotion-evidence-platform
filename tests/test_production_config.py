import pytest
from promotion_gateway.config import Settings
from pydantic import SecretStr, ValidationError


def _production_values() -> dict[str, object]:
    return {
        "_env_file": None,
        "app_env": "production",
        "allowed_hosts": ["promotion.example.test"],
        "demo_auth_enabled": False,
        "cursor_signing_secret": SecretStr("production-cursor-signing-secret-32-chars"),
        "web_origin": "https://promotion.example.test",
        "oidc_issuer": "https://identity.example.test",
        "oidc_audience": "promotion-api",
        "oidc_jwks_url": "https://identity.example.test/.well-known/jwks.json",
        "database_url": SecretStr(
            "postgresql+psycopg://promotion:production-secret@postgres.example.test/"
            "promotion?sslmode=verify-full"
        ),
        "database_tls_required": True,
        "redis_url": SecretStr("rediss://:production-secret@redis.example.test:6379/0"),
        "kafka_bootstrap_servers": "kafka.example.test:9093",
        "kafka_security_protocol": "SASL_SSL",
        "kafka_sasl_username": "promotion-service",
        "kafka_sasl_password": SecretStr("production-kafka-password"),
        "qdrant_url": "https://qdrant.example.test",
        "qdrant_api_key": SecretStr("production-qdrant-key"),
        "minio_endpoint": "https://objects.example.test",
        "minio_access_key": SecretStr("production-access-key"),
        "minio_secret_key": SecretStr("production-object-secret"),
        "minio_auto_create_bucket": False,
        "superdocs_api_key": SecretStr("production-superdocs-secret"),
        "metrics_enabled": True,
        "metrics_bearer_token": SecretStr("m" * 40),
        "rate_limit_enabled": True,
    }


def test_production_configuration_accepts_hardened_values() -> None:
    settings = Settings.model_validate(_production_values())

    assert settings.app_env == "production"
    assert settings.oidc_configured is True
    assert settings.kafka_client_config["security.protocol"] == "SASL_SSL"


def test_production_configuration_rejects_local_defaults() -> None:
    with pytest.raises(ValidationError, match="Production configuration rejected"):
        Settings(app_env="production")
