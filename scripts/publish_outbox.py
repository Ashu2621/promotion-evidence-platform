from evidence_worker.events import OutboxPublisher

if __name__ == "__main__":
    published = OutboxPublisher().publish_batch()
    print(f"Published {published} outbox event(s).")
