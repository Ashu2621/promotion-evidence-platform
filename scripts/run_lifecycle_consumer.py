from evidence_worker.events import LifecycleInboxConsumer


def main() -> None:
    consumer = LifecycleInboxConsumer()
    print("Lifecycle inbox consumer started.", flush=True)
    try:
        while True:
            consumer.consume_one(timeout_seconds=1.0)
    except KeyboardInterrupt:
        pass
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
