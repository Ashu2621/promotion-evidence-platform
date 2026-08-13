import argparse
import json
from dataclasses import asdict

from evidence_worker.rebuild import rebuild_vector_index
from promotion_gateway.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rebuild a Qdrant evidence collection from canonical PostgreSQL chunks."
    )
    parser.add_argument("--collection")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Explicitly allow replacing an existing exact collection.",
    )
    args = parser.parse_args()
    report = rebuild_vector_index(
        get_settings(),
        collection=args.collection,
        replace=args.replace,
    )
    print(json.dumps(asdict(report), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
