#!/usr/bin/env python3
"""
setup_im_labs.py  --  TRAINER-SIDE setup for the Incident Management labs (ServiceNow developer instance).

Creates (idempotently) the groups, callers, CIs, knowledge article and the pre-loaded practice tickets that the
Day 1 / Day 2 labs and the production scenarios expect. Learners never run this; they only use the browser.

STATUS: NOT TESTED against a live ServiceNow instance (written against the standard Table API; exercised only
against a local mock server). Run with --dry-run first, then on ONE instance, then on the rest.

SECURITY: no credentials are stored in this file. Supply them with environment variables:
    SN_INSTANCE  e.g. https://dev12345.service-now.com
    SN_USER      admin user name
    SN_PASS      password (or leave unset and you are prompted)
Never commit or share the password. Use a throw-away developer instance.

Usage:
    python setup_im_labs.py --data-dir ./Lab_Data --dry-run
    python setup_im_labs.py --data-dir ./Lab_Data                 # create everything
    python setup_im_labs.py --data-dir ./Lab_Data --only tickets  # only the incidents
    python setup_im_labs.py --data-dir ./Lab_Data --cleanup       # delete incidents created by this script
Needs Python 3.8+, standard library only.
"""
import argparse, base64, csv, getpass, json, os, sys, time
import urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone

PREFIX = "IMLAB-"
CI_TABLES = {"cmdb_ci_service": "cmdb_ci_service", "cmdb_ci_appl": "cmdb_ci_appl", "cmdb_ci_linux_server": "cmdb_ci_linux_server"}
STATE = {"new": "1", "in_progress": "2", "on_hold": "3", "resolved": "6", "closed": "7"}

class SN:
    def __init__(self, base, user, pw, dry):
        self.base, self.dry = base.rstrip("/"), dry
        self.auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
        self.cache = {}
    def call(self, method, path, params=None, body=None):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": self.auth, "Accept": "application/json", "Content-Type": "application/json"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    txt = r.read().decode()
                    return json.loads(txt) if txt else {}
            except urllib.error.HTTPError as e:
                if e.code in (429, 503) and attempt < 2: time.sleep(2 * (attempt + 1)); continue
                raise SystemExit(f"HTTP {e.code} on {method} {path}: {e.read().decode()[:300]}")
            except urllib.error.URLError as e:
                raise SystemExit(f"Cannot reach {self.base}: {e.reason}. Is the instance awake?")
    def find(self, table, field, value):
        key = (table, field, value)
        if key in self.cache: return self.cache[key]
        res = self.call("GET", f"/api/now/table/{table}", {"sysparm_query": f"{field}={value}", "sysparm_limit": "1", "sysparm_fields": "sys_id,number,name"})
        rows = res.get("result", [])
        sid = rows[0]["sys_id"] if rows else None
        if sid: self.cache[key] = sid
        return sid
    def create(self, table, body):
        if self.dry: return "DRYRUN"
        return self.call("POST", f"/api/now/table/{table}", None, body)["result"]
    def patch(self, table, sid, body):
        if self.dry: return {}
        return self.call("PATCH", f"/api/now/table/{table}/{sid}", None, body)["result"]
    def delete(self, table, sid):
        if self.dry: return
        self.call("DELETE", f"/api/now/table/{table}/{sid}")

def rows(path):
    with open(path, newline="", encoding="utf-8") as f: return list(csv.DictReader(f))
def log(msg): print(msg, flush=True)

def load_simple(sn, table, key, items, mapper, label):
    made = skipped = 0
    for it in items:
        if sn.find(table, key, it[key if key in it else "name"]): skipped += 1; continue
        sn.create(table, mapper(it)); made += 1
    log(f"  {label}: created {made}, already present {skipped}")

def step_groups(sn, d):
    log("Groups")
    load_simple(sn, "sys_user_group", "name", rows(d + "/groups.csv"), lambda r: {"name": r["name"], "description": r["description"]}, "groups")

def step_callers(sn, d):
    log("Callers (no passwords are set; they are reference records, not login accounts)")
    load_simple(sn, "sys_user", "user_name", rows(d + "/callers.csv"),
        lambda r: {"user_name": r["user_name"], "first_name": r["first_name"], "last_name": r["last_name"], "email": r["email"], "title": r["title"], "web_service_access_only": "false"}, "callers")

def step_cis(sn, d):
    log("Configuration items")
    made = skipped = 0
    for r in rows(d + "/cis.csv"):
        table = CI_TABLES.get(r["ci_class"])
        if not table: log(f"  skip {r['name']}: unknown class {r['ci_class']}"); continue
        if sn.find(table, "name", r["name"]): skipped += 1; continue
        sn.create(table, {"name": r["name"], "short_description": r["short_description"]}); made += 1
    log(f"  CIs: created {made}, already present {skipped}")

def step_kb(sn, d):
    log("Knowledge article")
    kb = sn.find("kb_knowledge_base", "title", "IT") or sn.find("kb_knowledge_base", "title", "Knowledge") 
    for r in rows(d + "/knowledge.csv"):
        if sn.find("kb_knowledge", "short_description", r["short_description"]): log("  already present"); continue
        body = {"short_description": r["short_description"], "text": r["text"], "workflow_state": "published"}
        if kb: body["kb_knowledge_base"] = kb
        else: log("  WARNING: no knowledge base titled IT found; article created without one (fix by hand)")
        sn.create("kb_knowledge", body); log("  created (check it shows as Published)")

def step_tickets(sn, d, out_rows):
    log("Practice tickets")
    files = ["incidents_lab2_misclassified.csv", "incidents_lab3_misrouted.csv", "incidents_p1_and_disk.csv", "incidents_lab5_repeats.csv", "incidents_day2_MI1_MI3.csv"]
    now = datetime.now(timezone.utc)
    for fn in files:
        made = skipped = 0
        for r in rows(f"{d}/{fn}"):
            cid = r["correlation_id"]
            if sn.find("incident", "correlation_id", cid): skipped += 1; continue
            desc = r.get("description") or r["short_description"]
            if r.get("opened_at_local"): desc += f"\nLab clock: ticket opened {r['opened_at_local']}."
            if r.get("priority_note"): desc += f"\nExpected: {r['priority_note']}."
            body = {"short_description": r["short_description"], "description": desc, "correlation_id": cid,
                    "impact": r.get("impact") or "2", "urgency": r.get("urgency") or "2", "state": STATE["in_progress"]}
            if not r.get("impact") and r.get("priority_note"):   # Day 2 MI rows: derive from priority note
                body["impact"], body["urgency"] = ("1", "1") if r["priority_note"].startswith("P1") else ("1", "2")
            if r.get("caller"):
                cid_ = sn.find("sys_user", "user_name", r["caller"]); 
                if cid_: body["caller_id"] = cid_
            if r.get("cmdb_ci"):
                for t in CI_TABLES.values():
                    s = sn.find(t, "name", r["cmdb_ci"])
                    if s: body["cmdb_ci"] = s; break
            if r.get("assignment_group"):
                g = sn.find("sys_user_group", "name", r["assignment_group"])
                if g: body["assignment_group"] = g
            if r.get("days_ago"): body["opened_at"] = (now - timedelta(days=int(r["days_ago"]))).strftime("%Y-%m-%d %H:%M:%S")
            res = sn.create("incident", body); made += 1
            num = res.get("number", "DRYRUN") if isinstance(res, dict) else "DRYRUN"
            if r.get("state") == "Resolved" and isinstance(res, dict) and res.get("sys_id"):
                sn.patch("incident", res["sys_id"], {"state": STATE["resolved"], "close_code": r.get("close_code") or "Solved (Work Around)", "close_notes": r.get("close_notes") or "Resolved (lab data)."})
            out_rows.append([cid, num, r["short_description"]])
        log(f"  {fn}: created {made}, already present {skipped}")

def cleanup(sn):
    log(f"Deleting incidents whose correlation_id starts with {PREFIX}")
    res = sn.call("GET", "/api/now/table/incident", {"sysparm_query": f"correlation_idSTARTSWITH{PREFIX}", "sysparm_fields": "sys_id,number,correlation_id", "sysparm_limit": "500"})
    for r in res.get("result", []):
        log(f"  delete {r['number']} ({r['correlation_id']})"); sn.delete("incident", r["sys_id"])

def main():
    ap = argparse.ArgumentParser(description="Create Incident Management lab data in a ServiceNow developer instance (trainer only).")
    ap.add_argument("--data-dir", default="./Lab_Data"); ap.add_argument("--instance", default=os.environ.get("SN_INSTANCE"))
    ap.add_argument("--only", help="comma list: groups,callers,cis,kb,tickets"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cleanup", action="store_true", help="delete incidents created by this script (correlation_id IMLAB-*)")
    ap.add_argument("--out", default="ticket_numbers.csv", help="where to write the created ticket numbers")
    a = ap.parse_args()
    if not a.instance: sys.exit("Set SN_INSTANCE (e.g. https://dev12345.service-now.com) or pass --instance")
    user = os.environ.get("SN_USER") or input("ServiceNow admin user: ")
    pw = os.environ.get("SN_PASS") or getpass.getpass("Password (not stored): ")
    sn = SN(a.instance, user, pw, a.dry_run)
    if a.dry_run: log("DRY RUN: reads happen, nothing is created or deleted")
    if a.cleanup: cleanup(sn); return
    steps = (a.only.split(",") if a.only else ["groups", "callers", "cis", "kb", "tickets"]); out_rows = []
    if "groups" in steps: step_groups(sn, a.data_dir)
    if "callers" in steps: step_callers(sn, a.data_dir)
    if "cis" in steps: step_cis(sn, a.data_dir)
    if "kb" in steps: step_kb(sn, a.data_dir)
    if "tickets" in steps: step_tickets(sn, a.data_dir, out_rows)
    if out_rows and not a.dry_run:
        with open(a.out, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["correlation_id", "number", "short_description"]); w.writerows(out_rows)
        log(f"Ticket numbers written to {a.out}")
    log("Done. Now run the dry-run checklist in the Instructor Guide (section 4).")
if __name__ == "__main__": main()
