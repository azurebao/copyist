"""One background run at a time: a list of items, a few workers, a stop button."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time
import traceback
import uuid

from . import pipeline


class Jobs:
    def __init__(self, settings):
        self.settings = settings
        self.lock = threading.Lock()
        self.current = None
        self.history = []

    def start(self, project, ids, *, mode, languages, rotation=None):
        with self.lock:
            if self.current and self.current["state"] in ("running", "stopping"):
                raise RuntimeError("A run is already in progress")
            ids = list(dict.fromkeys(ids))
            if not ids:
                raise ValueError("Nothing selected")
            job = {"id": uuid.uuid4().hex[:12], "source": str(project.source), "state": "running",
                   "mode": mode, "languages": languages, "total": len(ids), "done": 0, "failed": 0,
                   "started": time.time(), "finished": None, "running": [], "events": [],
                   "stop": threading.Event()}
            self.current = job
        thread = threading.Thread(target=self._run, args=(job, project, ids, mode, languages, rotation), daemon=True)
        thread.start()
        return self.view(job)

    def _run(self, job, project, ids, mode, languages, rotation):
        workers = max(1, min(8, int(self.settings.get("workers") or 1)))

        def one(item_id):
            if job["stop"].is_set():
                return
            with self.lock:
                job["running"].append(item_id)
            try:
                summary = pipeline.process(project, item_id, self.settings, mode=mode,
                                           languages=languages, rotation=rotation)
                event = {"id": item_id, "status": summary["status"], "error": summary.get("error")}
            except Exception as exc:  # one bad file never stops the run
                event = {"id": item_id, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                traceback.print_exc()
            with self.lock:
                job["running"].remove(item_id)
                job["done"] += 1
                if event["status"] in ("failed", "empty"):
                    job["failed"] += 1
                job["events"].append({**event, "at": time.time()})
                del job["events"][:-500]

        try:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="copyist") as pool:
                list(pool.map(one, ids))
        finally:
            with self.lock:
                job["state"] = "stopped" if job["stop"].is_set() else "finished"
                job["finished"] = time.time()
                self.history = ([self.view(job)] + self.history)[:10]

    def stop(self):
        with self.lock:
            if self.current and self.current["state"] == "running":
                self.current["stop"].set()
                self.current["state"] = "stopping"
                return True
        return False

    def view(self, job=None):
        job = job or self.current
        if not job:
            return None
        return {k: (list(v) if isinstance(v, list) else v) for k, v in job.items() if k != "stop"}

    def status(self, since=0):
        with self.lock:
            view = self.view()
            if view:
                view["events"] = [e for e in view["events"] if e["at"] > since]
            return view
