"""Deadline Night: test your own cluster with the same tests that the grader runs.

    python selfcheck.py <roll>.json access.txt            # everything, 8 to 15 minutes
    python selfcheck.py <roll>.json access.txt --quick    # only cluster and answers, about 1 minute

Run it on your laptop (port 6443 must be open) or on your master node. Needs only Python 3.8+.
The real grader uses other seeds. It kills pods and removes all pods from your worker node, then puts everything back."""
import argparse, base64, json, ssl, sys, time, urllib.error, urllib.request

NS = "pdc"
PROXY = f"/api/v1/namespaces/{NS}/services/checker:8000/proxy"
PODS = f"/api/v1/namespaces/{NS}/pods"
DEPLOY = f"/apis/apps/v1/namespaces/{NS}/deployments"


class Problem(Exception):
    """Something in the student's cluster does not work; the text says what."""


# ------------------------------------------------------------------ talking to the cluster
class Cluster:
    def __init__(self, access_code):
        try:
            d = json.loads(base64.b64decode("".join(access_code.split())))
            self.server, self.token = d["server"].rstrip("/"), d["token"]
            ca = base64.b64decode(d["ca"]).decode()
            if not self.server.startswith("https://"): raise ValueError
            self.tls = ssl.create_default_context(cadata=ca)
            self.tls.check_hostname = False              # the certificate itself is still checked
        except Exception:
            raise Problem("the access code is damaged: paste the whole line from access.txt")

    def call(self, method, path, body=None, kind="application/json", timeout=20):
        """-> (http status, parsed answer). Status 0 means: no connection."""
        req = urllib.request.Request(self.server + path, method=method,
                                     data=None if body is None else json.dumps(body).encode())
        req.add_header("Authorization", "Bearer " + self.token)
        if body is not None: req.add_header("Content-Type", kind)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self.tls) as r:
                code, raw = r.status, r.read(5_000_000)
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read(100_000)
        except Exception as e:
            return 0, f"{type(e).__name__}: {e}"
        try: return code, json.loads(raw)
        except Exception: return code, raw.decode("utf8", "replace")[:300]

    def need(self, method, path, what, **kw):
        for attempt in range(4):
            code, d = self.call(method, path, **kw)
            if code in (200, 201): return d
            if code in (401, 403, 404): break
            time.sleep(3)
        raise Problem(f"{what}: " + ("no connection to the cluster" if code == 0 else f"HTTP {code}"))

    def nodes(self): return self.need("GET", "/api/v1/nodes", "cannot read the nodes")["items"]
    def deployment(self, name): return self.need("GET", f"{DEPLOY}/{name}", f"Deployment '{name}' not found")

    def pods(self, deployment, stopping=False):
        """Living pods of one Deployment; with stopping=True also those that are still shutting down."""
        want = deployment["spec"]["selector"]["matchLabels"]
        return [p for p in self.need("GET", PODS, "cannot read the pods")["items"]
                if want.items() <= (p["metadata"].get("labels") or {}).items()
                and (stopping or not p["metadata"].get("deletionTimestamp")) and p["status"].get("phase") not in ("Failed", "Succeeded")]

    def kill(self, pod):                                  # like a crash: no time to say goodbye
        self.call("DELETE", f"{PODS}/{pod['metadata']['name']}?gracePeriodSeconds=0")

    def scale(self, n, wait=150):
        self.need("PATCH", f"{DEPLOY}/helper/scale", "cannot change the number of helper pods", body={"spec": {"replicas": n}},
                  kind="application/merge-patch+json")
        end, dep = time.time() + wait, self.deployment("helper")
        while time.time() < end:
            pods = self.pods(dep, stopping=True)          # a stopping pod can go on working for 30 s, so wait for it
            if len(pods) == n and all(is_ready(p) for p in pods): return pods
            time.sleep(1.5)
        raise Problem(f"after changing to {n} helper pods, not all of them became Ready in {wait} s")

    def cordon(self, node, closed):
        self.need("PATCH", f"/api/v1/nodes/{node}", "cannot cordon the node",
                  body={"spec": {"unschedulable": closed or None}}, kind="application/merge-patch+json")


def same_top(got, want):
    """The 5 best pairs in any order; [4, 1, 910] is the same as [1, 4, 910]. If several pairs share the lowest of the
    5 scores, any of them may be in the list."""
    try:
        got, want = ([(min(i, j), max(i, j), s) for i, j, s in rows] for rows in (got, want))
        low = min((s for _, _, s in want), default=0)
        return (len({(i, j) for i, j, _ in got}) == len(got) == len(want)
                and sorted(s for _, _, s in got) == sorted(s for _, _, s in want)
                and {p for p in got if p[2] > low} == {p for p in want if p[2] > low})
    except (TypeError, ValueError): return False          # not a list of [report, report, score]


def is_ready(x): return any(c["type"] == "Ready" and c["status"] == "True" for c in x["status"].get("conditions", []))


# ------------------------------------------------------------------ the tests
class Tests:
    """jobs(wanted) -> (seed, reports, correct result) for a job of about the wanted size."""
    TARGET_T1 = 80                 # seconds that the run with 1 helper should take
    SPEED = {2: [(1.4, 1.0), (1.2, 0.5)], 4: [(2.2, 1.0), (1.6, 0.5)]}      # helpers: [(speedup needed, marks)]
    JOB_LIMIT = 600                # seconds; a job that takes longer has failed

    def __init__(self, cluster, roll, jobs, log=print):
        self.c, self.roll, self.jobs, self.log = cluster, roll.upper(), jobs, log
        self.marks, self.notes, self.facts = {}, [], {}

    def mark(self, name, got, out_of, text):
        self.marks[name] = got
        self.log(f"  [{got:g}/{out_of:g}] {name}: {text}")
        if got < out_of: self.notes.append(f"{name}: {text}")

    # ---- one job from start to end
    def job(self, reports, crash=None):
        """Runs a job; calls crash(tasks_done) once, somewhere in the middle. -> dict(good, seconds, text, ...)"""
        seed, reports, truth = self.jobs(reports)
        code, d = self.c.call("POST", PROXY + "/jobs", {"seed": seed, "reports": reports}, timeout=30)
        if code not in (200, 201, 202) or not isinstance(d, dict) or "job_id" not in d:
            raise Problem(f"POST /jobs did not return a job_id (HTTP {code}: {str(d)[:120]})")
        start, job, crashed, down = time.time(), d["job_id"], None, time.time()
        while True:
            code, d = self.c.call("GET", f"{PROXY}/jobs/{job}", timeout=15)
            now = time.time()
            if code == 200 and isinstance(d, dict) and "status" in d:
                down, done, total = now, d.get("tasks_done") or 0, d.get("tasks_total") or 0
                if d["status"] == "done": break
                if crashed and "back" not in crashed:
                    crashed["back"] = done                # first answer after the crash
                if crash and not crashed and total and 0.1 <= done / total <= 0.7:
                    crash(done); crashed = {"done": done}
            elif code == 404 and crashed:
                raise Problem("after the crash the coordinator did not know the job any more (save it on the volume)")
            elif now - down > 150:
                raise Problem(f"the coordinator did not answer for 150 s (HTTP {code})")
            if now - start > self.JOB_LIMIT:
                raise Problem(f"job not finished after {self.JOB_LIMIT} s ({d.get('tasks_done') if isinstance(d, dict) else '?'} tasks done)")
            time.sleep(0.5)
        res = d.get("result") or {}
        wrong = [k for k in ("compared", "flagged") if res.get(k) != truth[k]] + ([] if same_top(res.get("top"), truth["top"]) else ["top"])
        good, text = not wrong, "wrong answer, different in: " + ", ".join(wrong) if wrong else "answer is correct"
        return dict(good=good, seconds=now - start, text=text, reports=reports, crashed=crashed, helpers=d.get("helpers") or {})

    # ---- 1) the cluster (2 marks)
    def cluster(self):
        roll, nodes = self.roll.lower(), self.c.nodes()
        by = {n["metadata"]["name"]: n for n in nodes}
        m, w = f"pdc-{roll}-master", f"pdc-{roll}-worker"
        bad = []
        if set(by) != {m, w}: bad.append(f"nodes are {sorted(by)}, expected {m} and {w}")
        else:
            info = [by[x]["status"]["nodeInfo"] for x in (m, w)]
            if not all(is_ready(n) for n in nodes): bad.append("a node is not Ready")
            if not all("k3s" in i["kubeletVersion"] for i in info): bad.append("this is not k3s")
            if info[0]["systemUUID"] == info[1]["systemUUID"] or info[0]["machineID"] == info[1]["machineID"]:
                bad.append("both nodes are the same machine")
            if by[w].get("spec", {}).get("unschedulable"): self.c.cordon(w, False)      # left over from a test that was stopped
            if "node-role.kubernetes.io/control-plane" in by[w]["metadata"].get("labels", {}): bad.append("the worker node is also a master")
        code, who = self.c.call("GET", PROXY + "/whoami")
        if not isinstance(who, dict) or str(who.get("student_id", "")).upper() != self.roll:
            bad.append(f"GET /whoami does not say {self.roll} (HTTP {code})"); self.facts["whoami"] = str(who)[:60]
        self.mark("two nodes", 0 if bad else 0.5, 0.5, "; ".join(bad) or "two Ready k3s nodes, names and roll number correct")

        bad, co, he = [], None, None
        try: co = self.c.deployment("coordinator")
        except Problem as e: bad.append(str(e))
        try: he = self.c.deployment("helper")
        except Problem as e: bad.append(str(e))
        if co:
            vols = [v for v in co["spec"]["template"]["spec"].get("volumes", []) if "persistentVolumeClaim" in v]
            if not vols: bad.append("the coordinator has no PersistentVolumeClaim")
            pods = self.c.pods(co)
            if [p["spec"].get("nodeName") for p in pods] != [m]: bad.append("there must be 1 coordinator pod, on the master node")
        self.mark("objects", 0 if bad else 0.5, 0.5, "; ".join(bad) or "coordinator with volume on the master node, helper Deployment")

        bad = []
        if co:
            box = co["spec"]["template"]["spec"]["containers"][0]
            bad += [f"the coordinator has no {p}" for p in ("readinessProbe", "livenessProbe") if p not in box]
        if he:
            for box in he["spec"]["template"]["spec"]["containers"]:
                limit = ((box.get("resources") or {}).get("limits") or {}).get("cpu")
                if str(limit) not in ("500m", "0.5"): bad.append(f"the helper cpu limit is {limit}, must be 500m")
        code, h = self.c.call("GET", f"/apis/autoscaling/v2/namespaces/{NS}/horizontalpodautoscalers")
        if isinstance(h, dict) and h.get("items"): bad.append("delete the HorizontalPodAutoscaler before grading")
        self.mark("probes and limits", 0 if bad or not (co and he) else 0.5, 0.5, "; ".join(bad) or "probes and CPU limit are set")

        if not he: raise Problem("without a Deployment called helper nothing else can be tested")
        def places(pods): return sorted({p["spec"].get("nodeName") for p in pods})
        where = places(self.c.scale(4))
        if len(where) < 2: where = places(self._rebalance())       # all on one node after a restart? start them again
        self.mark("spread", 0.5 if len(where) == 2 else 0, 0.5, f"4 helper pods run on {', '.join(where)}")
        self.facts["image"] = he["spec"]["template"]["spec"]["containers"][0]["image"]
        self.facts["image_id"] = self.c.pods(he)[0]["status"]["containerStatuses"][0].get("imageID", "")

    # ---- 2) correct answers (2 marks)
    def answers(self):
        small = self.job(300)
        self.mark("small job", 1 if small["good"] else 0, 1, f"{small['reports']} reports: {small['text']}")
        big = self.job(1500)
        self.mark("big job", 1 if big["good"] else 0, 1, f"{big['reports']} reports in {big['seconds']:.0f} s: {big['text']}")
        self.good = small["good"] and big["good"]
        pairs = big["reports"] * (big["reports"] - 1) / 2
        # size of the later jobs, so that one helper needs about TARGET_T1 seconds (4 helpers did the big job)
        self.size = int(min(6000, max(600, big["reports"] * (self.TARGET_T1 / max(2.5 * big["seconds"], 1)) ** 0.5)))
        self.facts["pairs_per_s"] = round(pairs / big["seconds"])

    # ---- 3) speed (2 marks)
    def speed(self):
        took = {}
        for attempt in (1, 2):                            # not full marks? measure once more and keep the best times
            for n in (1, 2, 4):
                self.c.scale(n)
                r = self.job(self.size)
                if not r["good"]: raise Problem(f"with {n} helpers: {r['text']}")
                took[n] = min(took.get(n, 1e9), r["seconds"])
                self.log(f"        {n} helper(s): {r['seconds']:.1f} s for {r['reports']} reports")
            if all(took[1] / took[n] >= steps[0][0] for n, steps in self.SPEED.items()): break
        self.facts.update(t1=round(took[1], 1), t2=round(took[2], 1), t4=round(took[4], 1), speedup4=round(took[1] / took[4], 2))
        for n, steps in self.SPEED.items():
            s = took[1] / took[n]
            self.mark(f"speedup {n} helpers", next((m for need, m in steps if s >= need), 0), 1, f"{s:.2f}x (full marks from {steps[0][0]}x)")

    # ---- 4) crashes (2 marks)
    def _crash(self, name, marks, what, action):
        size = self.size
        for attempt in range(3):
            r = self.job(size, crash=action)
            if r["crashed"]: break
            size = int(size * 1.6)                        # finished before we could break anything: use a bigger job
        else:
            raise Problem(f"{name}: the job was over before the crash")
        before, back = r["crashed"]["done"], r["crashed"].get("back", r["crashed"]["done"])
        kept = back >= 0.8 * before
        ok = r["good"] and kept
        self.mark(name, marks if ok else 0, marks, f"{what} after {before} tasks; {r['text']}"
                  + ("" if kept else f"; but progress fell from {before} to {back} tasks"))

    def crashes(self):
        helpers, coord = self.c.deployment("helper"), self.c.deployment("coordinator")
        self.c.scale(4)
        tests = [("helpers die", 0.5, "killed 2 of 4 helper pods", lambda _: [self.c.kill(p) for p in self.c.pods(helpers)[:2]]),
                 ("coordinator dies", 0.5, "killed the coordinator", lambda _: [self.c.kill(p) for p in self.c.pods(coord)])]
        for t in tests: self._safe(t[0], t[1], lambda: (self.c.scale(4), self._crash(*t)))
        node = f"pdc-{self.roll.lower()}-worker"

        def lose_node(_):
            self.c.cordon(node, True)
            for d in (helpers, coord):
                for p in self.c.pods(d):
                    if p["spec"].get("nodeName") == node: self.c.kill(p)
        try:
            self._safe("worker node lost", 1, lambda: (self._rebalance(), self._crash("worker node lost", 1, "removed all pods from the worker node", lose_node)))
        finally:
            self.c.cordon(node, False)                    # always give the node back
            self._rebalance()

    def _rebalance(self):
        self.c.scale(0); return self.c.scale(4)

    def _safe(self, name, out_of, f):
        try: f()
        except Problem as e: self.mark(name, 0, out_of, str(e))

    def run(self, quick=False):
        names = {"cluster": ["two nodes", "objects", "probes and limits", "spread"], "answers": ["small job", "big job"],
                 "speed": ["speedup 2 helpers", "speedup 4 helpers"], "crashes": ["helpers die", "coordinator dies", "worker node lost"]}
        self.good = False
        for part in names:
            if quick and part in ("speed", "crashes"): continue
            self.log(part.upper())
            try:
                if part in ("speed", "crashes") and not self.good: raise Problem("not tested, because the answers must be right first")
                getattr(self, part)()
            except Problem as e:
                self.notes.append(f"{part}: {e}"); self.log(f"  PROBLEM: {e}")
                if part == "speed": self._safe("", 0, lambda: self.c.scale(4))
            for n in names[part]: self.marks.setdefault(n, 0)
        self.marks.pop("", None)
        return self.marks


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("card"); p.add_argument("access"); p.add_argument("--quick", action="store_true")
    a = p.parse_args()
    card = json.load(open(a.card, encoding="utf-8"))
    examples = sorted(card["examples"], key=lambda e: e["reports"])

    def jobs(wanted):                                     # the example on your card that is closest to the wanted size
        e = min(examples, key=lambda e: abs(e["reports"] - wanted)); return e["seed"], e["reports"], e["result"]
    try:
        t = Tests(Cluster(open(a.access).read()), card["student_id"], jobs)
        marks = t.run(a.quick)
    except Problem as e: sys.exit(f"PROBLEM: {e}")
    print(f"\nTotal: {sum(marks.values()):g} of {4 if a.quick else 8} marks (the report has 2 more)")
    if "speedup4" in t.facts: print(f"Speedup with 4 helpers, for the Google Form: {t.facts['speedup4']}")
