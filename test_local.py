"""python test_local.py: all card examples, then a job in which a helper and the coordinator are killed."""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

from checker import compare, fingerprints, score
from corpus import make_reports
from selfcheck import same_top

URL = "http://localhost:8123"
card = json.load(open("FA23-BCS-046.json"))


def check(got, want):
    assert (got["compared"], got["flagged"]) == (want["compared"], want["flagged"]) and same_top(got["top"], want["top"]), got


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(URL + path, data=data, headers={"Content-Type": "application/json"})
    for _ in range(50):
        try:
            return json.load(urllib.request.urlopen(request, timeout=5))
        except OSError:
            time.sleep(0.2)
    raise SystemExit("the coordinator does not answer")


step = card["step_by_step"]
reports = make_reports(step["seed"], step["reports"])
a, b = (fingerprints(reports[i]) for i in step["pair"])
assert (len(a), len(b), len(a & b), score(a, b)) == (122, 122, step["common"], step["score"])
for example in card["examples"]:
    start = time.time()
    prints = [fingerprints(r) for r in make_reports(example["seed"], example["reports"])]
    ready = time.time()
    check(compare(prints, 0, len(prints)), example["result"])
    print(f"{example['reports']} reports: right ({ready - start:.1f} s to prepare, {time.time() - ready:.1f} s to compare)")

with tempfile.TemporaryDirectory() as folder:
    env = {**os.environ, "DB_PATH": folder + "/checker.db", "PORT": "8123", "COORDINATOR_URL": URL}
    logs = open(folder + "/log", "w")

    def start(program):
        return subprocess.Popen([sys.executable, program], env=env, stdout=logs, stderr=logs)

    coordinator, helpers = start("coordinator.py"), [start("helper.py"), start("helper.py")]
    try:
        example = card["examples"][-1]
        job = call("/jobs", {"seed": example["seed"], "reports": example["reports"]})["job_id"]
        while call(f"/jobs/{job}")["tasks_done"] < 15:
            time.sleep(0.1)
        helpers[0].kill()
        coordinator.kill()
        coordinator.wait()
        coordinator = start("coordinator.py")
        after = call(f"/jobs/{job}")
        assert after["tasks_done"] >= 15, "finished work was lost"
        began = time.time()
        while (state := call(f"/jobs/{job}"))["status"] != "done":
            assert time.time() - began < 120, state
            time.sleep(0.3)
        check(state["result"], example["result"])
        assert 20 <= state["tasks_total"] <= 200
        print(f"after killing a helper and the coordinator at {after['tasks_done']} tasks: right, {state['helpers']}")
    finally:
        for process in [coordinator, *helpers]:
            process.kill()
