from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from langgraph.checkpoint.postgres import PostgresSaver
from promotion_gateway.config import get_settings


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    alembic_config = Config(root / "alembic.ini")
    command.upgrade(alembic_config, "head")

    database_url = get_settings().database_url.get_secret_value().replace(
        "postgresql+psycopg://",
        "postgresql://",
        1,
    )
    seed_sql = (root / "infrastructure" / "seed" / "demo.sql").read_text(encoding="utf-8")
    with psycopg.connect(database_url) as connection:
        connection.execute(seed_sql)
    with PostgresSaver.from_conn_string(database_url) as saver:
        saver.setup()
    print("Database migrated, LangGraph checkpoints initialized and synthetic demo seed applied.")


if __name__ == "__main__":
    main()
