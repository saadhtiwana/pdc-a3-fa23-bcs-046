"""Step 2: cuts jobs into tasks, gives them to helpers and adds up the answers.

Every task and answer is in SQLite, so a restarted coordinator goes on where the old one stopped.
"""
import json
import os
import sqlite3
import threading
import time
import uuid

from flask import Flask, jsonify, request, send_file

from checker import merge

STUDENT_ID = "FA23-BCS-046"
TASKS_PER_JOB = 80
LATE_AFTER = 20  # seconds

app = Flask(__name__)
lock = threading.Lock()
db = sqlite3.connect(os.environ.get("DB_PATH", "checker.db"), check_same_thread=False)
db.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, seed INTEGER, reports INTEGER);
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY, job_id TEXT, first INTEGER, last INTEGER,
        given_at REAL, helper TEXT, node TEXT, answer TEXT);
    CREATE INDEX IF NOT EXISTS tasks_by_job ON tasks (job_id);
    CREATE INDEX IF NOT EXISTS open_tasks ON tasks (id) WHERE answer IS NULL;
""")


def cut(reports):
    """Ranges (first, last) with about the same number of pairs: early reports have more partners."""
    total, ranges, first, pairs = reports * (reports - 1) // 2, [], 0, 0
    for i in range(reports - 1):
        pairs += reports - 1 - i
        if pairs * TASKS_PER_JOB >= total * (len(ranges) + 1):
            ranges.append((first, i + 1))
            first = i + 1
    return ranges


@app.get("/")
def page():
    return send_file("dashboard.html")


@app.get("/whoami")
def whoami():
    return jsonify(student_id=STUDENT_ID)


@app.post("/jobs")
def new_job():
    body = request.get_json()
    seed, reports = body.get("seed"), body.get("reports")
    if type(seed) is not int or type(reports) is not int or reports < 2:
        return jsonify(error="seed and reports must be whole numbers, with at least 2 reports"), 400
    job_id = uuid.uuid4().hex[:8]
    with lock, db:
        db.execute("INSERT INTO jobs VALUES (?, ?, ?)", (job_id, seed, reports))
        db.executemany("INSERT INTO tasks (job_id, first, last) VALUES (?, ?, ?)",
                       [(job_id, first, last) for first, last in cut(reports)])
    return jsonify(job_id=job_id)


@app.get("/jobs/<job_id>")
def progress(job_id):
    with lock:
        tasks = db.execute("SELECT helper, node, answer FROM tasks WHERE job_id = ?", (job_id,)).fetchall()
    if not tasks:
        return jsonify(error="unknown job"), 404
    finished = [task for task in tasks if task[2] is not None]
    helpers = {}
    for helper, node, _ in finished:
        helpers.setdefault(helper, {"node": node, "tasks": 0})["tasks"] += 1
    done = len(finished) == len(tasks)
    return jsonify(status="done" if done else "running", tasks_done=len(finished), tasks_total=len(tasks),
                   helpers=helpers, result=merge([json.loads(a) for _, _, a in finished]) if done else None)


@app.post("/next")
def next_task():
    """One statement picks and marks the task, so two helpers can never get the same one."""
    now = time.time()
    with lock, db:
        rows = db.execute("""
            UPDATE tasks SET given_at = ? WHERE id = (
                SELECT id FROM tasks WHERE answer IS NULL AND (given_at IS NULL OR given_at < ?)
                ORDER BY id LIMIT 1)
            RETURNING id, job_id, first, last""", (now, now - LATE_AFTER)).fetchall()
        if not rows:
            return jsonify(task=None)
        task_id, job_id, first, last = rows[0]
        seed, reports = db.execute("SELECT seed, reports FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return jsonify(task={"id": task_id, "job_id": job_id, "seed": seed, "reports": reports,
                         "first": first, "last": last})


@app.post("/finish")
def finish():
    """Only the first answer for a task is saved."""
    body = request.get_json()
    with lock, db:
        saved = db.execute("UPDATE tasks SET answer = ?, helper = ?, node = ? WHERE id = ? AND answer IS NULL",
                           (json.dumps(body["answer"]), body["helper"], body["node"], body["id"])).rowcount
    return jsonify(saved=bool(saved))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), threaded=True)
