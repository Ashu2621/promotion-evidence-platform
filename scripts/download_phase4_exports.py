from pathlib import Path

import httpx

BASE_URL = "http://127.0.0.1:8000/api/v1"
PACKET_ID = "pkt_-NP4oOJKe4qmd2dmyfhWYA"
OUTPUT = Path("output/phase4")


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=BASE_URL) as client:
        client.post("/auth/demo/session", json={"persona": "employee"}).raise_for_status()
        documents = client.get(f"/packets/{PACKET_ID}/documents").json()["items"]
        for exported in documents[0]["exports"]:
            response = client.get(exported["download_url"].removeprefix("/api/v1"))
            response.raise_for_status()
            target = OUTPUT / exported["filename"]
            target.write_bytes(response.content)
            print(f"{exported['format']}={target.resolve()}")


if __name__ == "__main__":
    main()
