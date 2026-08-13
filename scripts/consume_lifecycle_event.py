from evidence_worker.events import LifecycleInboxConsumer

if __name__ == "__main__":
    consumer = LifecycleInboxConsumer()
    try:
        consumed = consumer.consume_one(timeout_seconds=10)
        print("Consumed one lifecycle event." if consumed else "No lifecycle event available.")
    finally:
        consumer.close()
