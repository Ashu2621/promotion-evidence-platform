from evidence_worker.dispatch import dispatch_pending_jobs

if __name__ == "__main__":
    jobs = dispatch_pending_jobs()
    print(f"Dispatched {len(jobs)} queued evidence job(s).")
