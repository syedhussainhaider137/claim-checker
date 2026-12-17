"""Step 1: clean the files.

The bills were exported "as-is", so the same thing is written in several ways.
Four fixes, all plain code, no AI:

  1. Dates         a dash means year-month-day, a slash means month/day/year.
                   Anything else is not guessed at.
  2. Insurer names known spellings map to an insurer ID (table in rules.json).
                   A spelling never seen before is not guessed: every patient's
                   approvals are with one insurer, so the patient tells us.
  3. Codes         service codes and modifiers: capital letters, no spaces.
  4. Repeated rows a row is dropped only if every column matches an earlier row.
                   Same bill ID with different content goes to a person.

What must NOT be cleaned away: a blank approval number, a blank modifier and a
visit that is not "verified" are all evidence the checks need.

The original files are never changed. `report` records what was done, with
real before-and-after examples. Any fix except the dates can be skipped, to
show what happens without it.

The same cleaning runs on bills uploaded through the page. The one difference:
a row of the data pack that cannot be read stops the program, while an uploaded
row that cannot be read is left out and listed for a person.
"""
import csv
import datetime as dt
import os
from collections import defaultdict

from .rules import squash

# The fixes that can be switched off for a demonstration. Dates cannot: without
# that fix the bills with a slash date could not be read at all.
STEPS = {
    "names": "Insurer names",
    "codes": "Service codes",
    "modifiers": "Modifiers",
    "repeats": "Repeated rows",
}

COLUMNS = ["claim_id", "agency_id", "payer", "patient_id", "service_code", "date_of_service",
           "submitted_date", "units", "auth_id", "modifier", "frequency_code",
           "original_claim_id", "billed_amount"]


class SetAside(ValueError):
    """A row the app will not use, and puts in front of a person instead."""


def parse_date(text):
    t = text.strip()
    try:
        if "-" in t:
            return dt.datetime.strptime(t, "%Y-%m-%d").date()
        if "/" in t:
            return dt.datetime.strptime(t, "%m/%d/%Y").date()
    except ValueError:
        pass
    raise ValueError("the date %r is in a format the app does not know" % text)


def tidy_code(text):
    """Service codes and modifiers: 'u2 ' and ' U2' both become 'U2'."""
    return text.replace(" ", "").upper()


def number(text, what, kind):
    try:
        return kind(text)
    except ValueError:
        raise ValueError("the %s %r is not a number" % (what, text))


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class Data:
    """Everything the checks need, already cleaned."""

    def __init__(self):
        self.past = []        # bills the insurers have already answered
        self.unsent = []      # bills waiting to be sent (the pack's, plus any uploaded)
        self.approvals = {}   # approval number -> approval
        self.approvals_for = defaultdict(list)   # (patient, service, insurer) -> approvals
        self.visits_on = defaultdict(list)       # (patient, service, day it started) -> visits
        self.report = {}      # what the cleaning did

    def bill(self, bill_id):
        for b in self.past + self.unsent:
            if b["id"] == bill_id:
                return b
        return None


def load(folder, insurer_names, skip=(), uploads=()):
    """Read and clean the four files in `folder`, plus any uploaded bills.

    insurer_names: {'NORTHWINDHP': 'PY01', ...} from the rule list.
    skip: names from STEPS to leave undone (only for showing why they matter).
    uploads: [{'name': file name, 'rows': rows as dictionaries}, ...]
    """
    data = Data()
    report = {
        "slash_dates": 0, "insurer_names_mapped": 0, "service_codes_tidied": 0,
        "modifiers_tidied": 0, "repeated_rows_removed": 0, "needs_a_person": [],
        "skipped": sorted(skip), "spellings": {}, "new_names": {}, "uploads": [],
        "examples": {"dates": [], "codes": [], "modifiers": [], "repeats": []},
    }

    def example(kind, bill_id, before, after):
        if len(report["examples"][kind]) < 4:
            report["examples"][kind].append({"bill": bill_id, "before": before, "after": str(after)})

    # Approvals: one pot of units per patient and service, for a date range.
    insurers_of = defaultdict(set)     # patient -> the insurers that approved their care
    for r in read_csv(os.path.join(folder, "authorizations.csv")):
        a = {
            "id": r["auth_id"].strip(), "patient": r["patient_id"].strip(),
            "insurer": r["payer_id"].strip(), "service": tidy_code(r["service_code"]),
            "start": parse_date(r["start_date"]), "end": parse_date(r["end_date"]),
            "units": int(r["units_authorized"]),
        }
        data.approvals[a["id"]] = a
        data.approvals_for[(a["patient"], a["service"], a["insurer"])].append(a)
        insurers_of[a["patient"]].add(a["insurer"])

    # Visits: a visit belongs to the day it started, even if it runs past midnight.
    for r in read_csv(os.path.join(folder, "evv_visits.csv")):
        start = dt.datetime.strptime(r["clock_in"].strip(), "%Y-%m-%d %H:%M")
        end = dt.datetime.strptime(r["clock_out"].strip(), "%Y-%m-%d %H:%M")
        v = {
            "id": r["visit_id"].strip(), "caregiver": r["caregiver_id"].strip(),
            "patient": r["patient_id"].strip(), "service": tidy_code(r["service_code"]),
            "start": start, "end": end, "minutes": int((end - start).total_seconds() // 60),
            "status": r["verification_status"].strip(),
        }
        data.visits_on[(v["patient"], v["service"], start.date())].append(v)

    seen_rows = {}   # bill ID -> the raw row first seen with that ID

    def clean_row(r, where, line, source, counts):
        """One row of a bills file -> a cleaned bill, or None if it is a repeat.
        Raises ValueError, in plain words, if the row cannot be read."""
        bill_id = r["claim_id"].strip()

        # 4. Repeated rows: drop only an exact copy.
        if bill_id in seen_rows:
            if seen_rows[bill_id] != r:
                raise SetAside("bill %s appears twice with different content" % bill_id)
            report["repeated_rows_removed"] += 1
            counts["repeated"] += 1
            example("repeats", bill_id, "appears twice, every column identical", "one copy kept")
            if "repeats" not in skip:
                return None
            bill_id += " (copy)"          # fix switched off: the copy stays in

        # 1. Dates.
        visit_day = parse_date(r["date_of_service"])
        sent = parse_date(r["submitted_date"])
        units = number(r["units"], "units", int)
        amount = number(r["billed_amount"], "amount", float)
        seen_rows.setdefault(r["claim_id"].strip(), r)
        if "/" in r["date_of_service"] + r["submitted_date"]:
            report["slash_dates"] += 1
            if "/" in r["date_of_service"]:
                example("dates", bill_id, r["date_of_service"], visit_day)

        # 2. Insurer names.
        patient = r["patient_id"].strip()
        approval = r["auth_id"].strip()
        written = r["payer"].strip()
        insurer = insurer_names.get(squash(written))    # capitals, spaces and punctuation ignored
        spelling = report["spellings"].setdefault(
            written, {"written": written, "read_as": insurer or "new", "bills": 0})
        spelling["bills"] += 1
        read_from = "the name table"
        if insurer is None:
            # A spelling never seen before. Do not guess from the name. The
            # patient tells us: all of a patient's approvals are with one insurer.
            new = report["new_names"].setdefault(written, {
                "written": written, "bills": 0, "unread": 0, "bill_ids": [], "read_as": {}, "how": []})
            new["bills"] += 1
            new["bill_ids"].append(bill_id)
            theirs = insurers_of.get(patient, set())
            on_bill = data.approvals.get(approval)
            if len(theirs) == 1:
                insurer, read_from = next(iter(theirs)), "the patient's approvals"
            elif on_bill:
                insurer, read_from = on_bill["insurer"], "the approval number on the bill"
            else:
                # A new patient, or one with two insurers: only a person can say.
                insurer, read_from = written, "nothing"
                new["unread"] += 1
                report["needs_a_person"].append(
                    "%s line %d: bill %s names insurer %r, which is new, and the patient's approvals do not settle it."
                    % (where, line, bill_id, written))
            if insurer != written:
                new["read_as"][insurer] = new["read_as"].get(insurer, 0) + 1
                if read_from not in new["how"]:
                    new["how"].append(read_from)
        elif squash(written) != insurer:
            report["insurer_names_mapped"] += 1
        if "names" in skip:
            insurer = r["payer"]          # fix switched off: left as written

        # 3. Service codes and modifiers.
        service = tidy_code(r["service_code"])
        if service != r["service_code"]:
            report["service_codes_tidied"] += 1
            example("codes", bill_id, r["service_code"], service)
            if "codes" in skip:
                service = r["service_code"]
        modifier = tidy_code(r["modifier"])
        if modifier != r["modifier"]:
            report["modifiers_tidied"] += 1
            example("modifiers", bill_id, r["modifier"], modifier)
            if "modifiers" in skip:
                modifier = r["modifier"]

        frequency = r["frequency_code"].strip()
        if frequency not in ("1", "7"):
            report["needs_a_person"].append(
                "%s line %d: bill %s has frequency code %r. Treated as a new bill."
                % (where, line, bill_id, frequency))

        return {
            "id": bill_id, "source": source, "agency": r["agency_id"].strip(),
            "insurer": insurer, "insurer_read_from": read_from,
            "patient": patient, "service": service,
            "visit_day": visit_day, "sent": sent,
            "units": units, "approval": approval, "modifier": modifier,
            "corrected": frequency == "7", "original_id": r["original_claim_id"].strip(),
            "amount": amount, "uploaded": "",
            # Only past bills have an answer from the insurer.
            "status": (r.get("status") or "").strip(), "label": (r.get("denial_code") or "").strip(),
            "remark": (r.get("remark") or "").strip(),
            "as_written": {"insurer": r["payer"], "service": r["service_code"],
                           "modifier": r["modifier"], "visit_day": r["date_of_service"],
                           "sent": r["submitted_date"]},
        }

    def clean_rows(rows, where, source, forgiving=False):
        bills, counts = [], {"repeated": 0, "not_used": []}
        for line, r in enumerate(rows, start=2):
            try:
                bill = clean_row(r, where, line, source, counts)
            except ValueError as problem:
                # A row of the pack that cannot be read stops the program. A
                # clash between two rows, or a bad uploaded row, is set aside.
                if not forgiving and not isinstance(problem, SetAside):
                    raise ValueError("%s line %d: %s" % (where, line, problem))
                message = "%s line %d: %s. Not used." % (where, line, problem)
                counts["not_used"].append(message)
                report["needs_a_person"].append(message)
                continue
            if bill:
                bills.append(bill)
        return bills, counts

    data.past, _ = clean_rows(read_csv(os.path.join(folder, "claims_history.csv")), "claims_history.csv", "past")
    data.unsent, _ = clean_rows(read_csv(os.path.join(folder, "claims_to_check.csv")), "claims_to_check.csv", "unsent")
    report["past_bills"] = len(data.past)
    report["pack_unsent_bills"] = len(data.unsent)

    # Bills uploaded through the page get exactly the same cleaning.
    for upload in uploads:
        bills, counts = clean_rows(upload["rows"], upload["name"], "unsent", forgiving=True)
        for b in bills:
            b["uploaded"] = upload["name"]
        data.unsent.extend(bills)
        report["uploads"].append({"name": upload["name"], "rows": len(upload["rows"]), "added": len(bills),
                                  "repeated": counts["repeated"], "not_used": counts["not_used"]})

    report["unsent_bills"] = len(data.unsent)
    report["visits"] = sum(len(v) for v in data.visits_on.values())
    report["approvals"] = len(data.approvals)
    report["spellings"] = sorted(report["spellings"].values(), key=lambda s: (s["read_as"], -s["bills"]))
    report["new_names"] = sorted(report["new_names"].values(), key=lambda n: -n["bills"])
    data.report = report
    return data


def rows_from_text(text):
    """Turn the text of an uploaded CSV file into rows, after checking it has
    the same columns as the pack's bills file."""
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise ValueError("The file has no rows.")
    missing = [c for c in COLUMNS if c not in rows[0]]
    if missing:
        raise ValueError("The file is missing these columns: " + ", ".join(missing))
    return [{c: (r.get(c) or "") for c in COLUMNS} for r in rows]
