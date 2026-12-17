"""Step 7: the demo page.

A small web server from Python's standard library. It only listens on this
computer (127.0.0.1). The page has four screens:
    Bills to send        every unsent bill: our call, the reason, the fix
    Cleaning             what was messy in the files and how it was fixed
    Rules                the rule list, in plain words, with its sources
    How we know it works the score against the insurers' past answers

Two things can be done from the page, and neither is saved:
  * Upload a file of new bills. They get the same cleaning and the same checks
    as the pack's bills. They are kept only while the app runs.
  * Switch a rule or a cleaning fix off to see what it is worth. "Reset" puts
    everything back.
The rule list (rules.json) cannot be changed from the page.
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import clean, score
from .rules import Rules

HERE = os.path.dirname(os.path.abspath(__file__))


class App:
    def __init__(self, args, check):
        self.args, self.check = args, check
        self.lock = threading.Lock()
        self.uploads = []            # bills put in through the page
        self.reset()

    def reset(self):
        """Back to the saved rule list with every cleaning fix on."""
        self.rules = Rules.load(self.args.rules)
        self.skip = set()
        self.reload()

    def reload(self):
        self.data = clean.load(self.args.data, self.rules.insurer_names(), self.skip, self.uploads)
        self.recheck()

    def recheck(self):
        self.result = self.check(self.data, self.rules)
        self.board = score.scoreboard(self.data, self.result, self.rules)

    # ---- what the page shows ---------------------------------------------
    def changes(self, bill):
        """What the cleaning changed on this bill, as (what, before, after)."""
        raw, out = bill["as_written"], []
        if "/" in raw["visit_day"]:
            out.append(("visit day", raw["visit_day"], bill["visit_day"]))
        if "/" in raw["sent"]:
            out.append(("sent", raw["sent"], bill["sent"]))
        if raw["insurer"].strip() != bill["insurer"]:
            via = bill["insurer_read_from"]
            out.append(("insurer", raw["insurer"], bill["insurer"] + ("" if via == "the name table" else ", from " + via)))
        if raw["service"] != bill["service"]:
            out.append(("service", raw["service"], bill["service"]))
        if raw["modifier"] != bill["modifier"]:
            out.append(("modifier", raw["modifier"], bill["modifier"]))
        return out

    def row(self, bill):
        record = self.result[bill["id"]]
        why = next((p["why"] for p in record["problems"] if p["label"] == record["label"]), "")
        fix = record.get("fix")
        group = "fine" if record["verdict"] == "paid" else "fixable" if fix and fix["works"] else "stuck"
        return {
            "id": bill["id"], "insurer": bill["insurer"], "patient": bill["patient"],
            "service": bill["service"], "visit_day": bill["visit_day"], "sent": bill["sent"],
            "units": bill["units"], "amount": bill["amount"], "verdict": record["verdict"],
            "label": record["label"], "problems": [p["label"] for p in record["problems"]],
            "why": why, "group": group, "uploaded": bill["uploaded"],
            "changes": self.changes(bill) if bill["uploaded"] else [],
            "fix": None if not fix else {
                "works": fix["works"], "pays": fix.get("pays"),
                "text": " ".join(fix["steps"]) if fix["works"] else fix["advice"]},
        }

    def state(self):
        report = self.data.report
        return {
            "report": report, "board": self.board, "rules": self.rules.all(),
            "insurers": {i: self.rules.insurer_name(i) for i in self.rules.doc["insurers"]},
            "bills": [self.row(b) for b in self.data.unsent],
            "steps": clean.STEPS,
            "trying": {"rules_off": [r["id"] for r in self.rules.all() if not r["on"]],
                       "cleaning_off": sorted(self.skip)},
            "new_names": report["new_names"],      # spellings never seen, and how each was read
        }

    def detail(self, bill_id):
        bill = self.data.bill(bill_id)
        if not bill:
            return {"error": "No bill with ID %s" % bill_id}
        record = dict(self.result[bill_id])
        record["problems"] = [dict(p, rule_text=self.rules.get(p["rule"])["text"],
                                   rule_source=self.rules.get(p["rule"])["source"])
                              for p in record["problems"]]
        visits = self.data.visits_on.get((bill["patient"], bill["service"], bill["visit_day"]), [])
        return {"bill": bill, "record": record, "visits": visits,
                "approval": self.data.approvals.get(bill["approval"]),
                "insurer_name": self.rules.insurer_name(bill["insurer"]),
                "one_in": self.board["one_in"]}

    # ---- putting new bills in ----------------------------------------------
    def upload(self, name, text):
        rows = clean.rows_from_text(text)          # says in plain words if the file is not a bills file
        with self.lock:
            self.uploads.append({"name": os.path.basename(name or "") or "uploaded.csv", "rows": rows})
            self.reload()
            return self.state()

    def remove_uploads(self):
        with self.lock:
            self.uploads = []
            self.reload()
            return self.state()

    # ---- trying things out (nothing here is saved) --------------------------
    def changed(self, before):
        state = self.state()
        state["changed"] = {"wrong_before": before[0], "wrong_after": self.board["wrong_status"],
                            "bills_before": before[1], "bills_after": self.board["past_bills"]}
        return state

    def try_rule(self, rule_id, on):
        with self.lock:
            rule = self.rules.get(rule_id)
            if not rule:
                return {"error": "Unknown rule"}
            before = (self.board["wrong_status"], self.board["past_bills"])
            rule["on"] = bool(on)
            self.recheck()
            return self.changed(before)

    def try_cleaning(self, step, on):
        with self.lock:
            if step not in clean.STEPS:
                return {"error": "Unknown cleaning step"}
            before = (self.board["wrong_status"], self.board["past_bills"])
            self.skip.discard(step) if on else self.skip.add(step)
            self.reload()
            return self.changed(before)

    def try_reset(self):
        with self.lock:
            before = (self.board["wrong_status"], self.board["past_bills"])
            self.reset()
            return self.changed(before)


class Handler(BaseHTTPRequestHandler):
    app = None

    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json", status=200):
        if kind == "application/json":
            body = json.dumps(body, default=str).encode("utf-8")   # dates become text
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        try:
            if url.path == "/":
                with open(os.path.join(HERE, "page.html"), "rb") as f:
                    self.reply(f.read(), "text/html")
            elif url.path == "/api/state":
                self.reply(self.app.state())
            elif url.path == "/api/bill":
                self.reply(self.app.detail(query.get("id", [""])[0].strip()))
            else:
                self.reply({"error": "Not found"}, status=404)
        except Exception as problem:                      # show the reason on the page
            self.reply({"error": "%s: %s" % (type(problem).__name__, problem)}, status=500)

    def do_POST(self):
        app = self.app
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 2000000:
                return self.reply({"error": "That file is too large for this demo."})
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/upload":
                self.reply(app.upload(body.get("name"), body.get("text") or ""))
            elif self.path == "/api/remove-uploads":
                self.reply(app.remove_uploads())
            elif self.path == "/api/try-rule":
                self.reply(app.try_rule(body.get("id"), body.get("on")))
            elif self.path == "/api/try-cleaning":
                self.reply(app.try_cleaning(body.get("step"), body.get("on")))
            elif self.path == "/api/reset":
                self.reply(app.try_reset())
            else:
                self.reply({"error": "Not found"}, status=404)
        except ValueError as problem:                     # a file that is not a bills file
            self.reply({"error": str(problem)})
        except Exception as problem:
            self.reply({"error": "%s: %s" % (type(problem).__name__, problem)}, status=500)


def serve(args, check):
    Handler.app = App(args, check)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Claim checker is running at http://127.0.0.1:%d  (Ctrl+C to stop)" % args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
