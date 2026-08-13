import argparse
import re
import secrets
from urllib.parse import urlparse

import psycopg
from promotion_gateway.config import get_settings

_PERSONA_SCOPES = {
    "employee": (
        "artifacts:read",
        "artifacts:write",
        "packets:read",
        "packets:write",
        "reviews:read",
    ),
    "reviewer": (
        "artifacts:read",
        "packets:read",
        "reviews:decide",
        "reviews:read",
    ),
}
_TENANT_PATTERN = re.compile(r"^ten_[A-Za-z0-9_-]{6,64}$")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pre-provision one OIDC identity; no token or client secret is accepted."
    )
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--persona", choices=sorted(_PERSONA_SCOPES), required=True)
    return parser.parse_args()


def main() -> None:
    args = _arguments()
    issuer = args.issuer.strip().rstrip("/")
    parsed_issuer = urlparse(issuer)
    if parsed_issuer.scheme != "https" or not parsed_issuer.netloc:
        raise SystemExit("--issuer must be an HTTPS URL")
    if not _TENANT_PATTERN.fullmatch(args.tenant):
        raise SystemExit("--tenant is not a valid tenant public ID")
    if not 1 <= len(args.subject) <= 255:
        raise SystemExit("--subject must contain 1-255 characters")

    settings = get_settings()
    dsn = settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    public_id = f"usr_{secrets.token_urlsafe(16)}"
    scopes = _PERSONA_SCOPES[args.persona]
    with psycopg.connect(dsn) as connection:
        row = connection.execute(
            """
            INSERT INTO identity.users (
                id, tenant_id, public_id, email, display_name, persona,
                status, oidc_issuer, oidc_subject
            )
            SELECT gen_random_uuid(), id, %s, %s, %s, %s, 'ACTIVE', %s, %s
            FROM identity.tenants WHERE public_id=%s
            ON CONFLICT (tenant_id, email) DO UPDATE SET
                display_name=EXCLUDED.display_name,
                persona=EXCLUDED.persona,
                status='ACTIVE',
                oidc_issuer=EXCLUDED.oidc_issuer,
                oidc_subject=EXCLUDED.oidc_subject
            RETURNING id, tenant_id, public_id
            """,
            (
                public_id,
                args.email,
                args.display_name,
                args.persona,
                issuer,
                args.subject,
                args.tenant,
            ),
        ).fetchone()
        if row is None:
            raise SystemExit("Tenant was not found; provision the tenant before its users")
        connection.execute(
            "DELETE FROM identity.user_scopes WHERE tenant_id=%s AND user_id=%s",
            (row[1], row[0]),
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO identity.user_scopes (tenant_id,user_id,scope)
                VALUES (%s,%s,%s)""",
                [(row[1], row[0], scope) for scope in scopes],
            )
    print(f"Provisioned user {row[2]} with {len(scopes)} least-privilege scopes.")


if __name__ == "__main__":
    main()
