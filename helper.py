"""Step 3: asks for a task, does it, sends the answer, asks again."""
import http.client
import json
import os
import socket
import time
import urllib.request

from checker import compare, fingerprints
from corpus import make_reports

COORDINATOR = os.environ.get("COORDINATOR_URL", "http://localhost:8000")
HELPER = os.environ.get("POD_NAME") or f"{socket.gethostname()}-{os.getpid()}"
NODE = os.environ.get("NODE_NAME") or socket.gethostname()


def ask(path, body):
    """Tries until the coordinator answers, so a finished answer survives a coordinator restart."""
    while True:
        try:
            call = urllib.request.Request(COORDINATOR + path, data=json.dumps(body).encode(),
                                          headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(call, timeout=10) as reply:
                return json.load(reply)
        except (OSError, ValueError, http.client.HTTPException) as error:
            print(f"{path}: {error}; trying again", flush=True)
            time.sleep(1)


def main():
    job_id, prints = None, []
    while True:
        task = ask("/next", {})["task"]
        if task is None:
            time.sleep(1)
            continue
        if task["job_id"] != job_id:
            prints = [fingerprints(report) for report in make_reports(task["seed"], task["reports"])]
            job_id = task["job_id"]
        answer = compare(prints, task["first"], task["last"])
        ask("/finish", {"id": task["id"], "helper": HELPER, "node": NODE, "answer": answer})
        print(f"job {job_id}: finished task {task['id']}", flush=True)


if __name__ == "__main__":
    main()
