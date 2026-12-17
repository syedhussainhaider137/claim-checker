"""Step 4: run every bill in order.

Three checks depend on earlier bills (units left on an approval, the daily
limit, duplicates). To answer them we do what the insurer does: go through the
bills in order and keep its books.

Decisions built in here:
  * Past bills come first, in the order they were sent. They are the bills the
    insurers have already answered. The unsent bills come after them, in the
    order they are due to be sent. Bill IDs are not in time order, so they are
    only used to break ties within a day.
  * No running totals. Each approval and each patient-day keeps a list of the
    bills counted against it, and "units used" is added up from that list
    every time it is needed. One wrong guess cannot pile up.
  * Only paid bills use up units. A past bill counts if the insurer paid it.
    An unsent bill counts if it passes every check. That is the safe side:
    when we are wrong, there is more room than we think, not less.
"""
from collections import Counter, defaultdict

from . import checks


def in_order(data):
    """Past bills as they were sent, then unsent bills as they are due to be sent."""
    by_day = lambda b: (b["sent"], b["id"])            # noqa: E731
    return sorted(data.past, key=by_day) + sorted(data.unsent, key=by_day)


def visit_key(bill):
    return (bill["insurer"], bill["patient"], bill["service"], bill["visit_day"])


class State:
    """The insurer's books at one moment in the replay."""

    def __init__(self):
        self.pots = defaultdict(list)   # approval number -> bills counted against it
        self.days = defaultdict(list)   # (patient, visit day) -> bills counted that day
        self.first = {}                 # visit -> the first bill for it

    def pot_used(self, approval_id):
        return sum(entry["units"] for entry in self.pots[approval_id])

    def day_used(self, patient, day):
        return sum(entry["units"] for entry in self.days[(patient, day)])

    def first_bill(self, bill):
        return self.first.get(visit_key(bill))

    def remember(self, bill):
        self.first.setdefault(visit_key(bill), bill)

    def count(self, bill, sure):
        """A paid bill uses up units. sure=False means an unsent bill we only
        expect to be paid."""
        entry = {"bill": bill["id"], "units": bill["units"], "sure": sure}
        if bill["approval"]:
            self.pots[bill["approval"]].append(entry)
        self.days[(bill["patient"], bill["visit_day"])].append(entry)


def as_written(bill, problems, state):
    """What happens to an unsent bill if it goes out unchanged."""
    return bill, not problems, {}


def snapshot(bill, problems, state, data, rules):
    """The numbers behind the two 'room' checks, kept for the explanation."""
    record = {"problems": problems}
    approval = checks.approval_that_fits(bill, data)
    if approval:
        entries = list(state.pots[approval["id"]])
        used = sum(e["units"] for e in entries)
        record["pot"] = {"approval": approval["id"], "approved": approval["units"],
                         "used": used, "left": approval["units"] - used, "entries": entries}
    limit = rules.one("daily_limit", bill["insurer"])
    if limit:
        entries = list(state.days[(bill["patient"], bill["visit_day"])])
        used = sum(e["units"] for e in entries)
        record["day"] = {"limit": limit["max_units"], "used": used,
                         "left": limit["max_units"] - used, "entries": entries}
    # Would it fit if the unsent bills ahead of it are refused? Then the answer
    # depends on them, and a person should look.
    for p in problems:
        book = record.get("pot") if p["label"] == "D02" else record.get("day") if p["label"] == "D06" else None
        if book:
            unsure = [e for e in book["entries"] if not e["sure"]]
            if unsure and bill["units"] <= book["left"] + sum(e["units"] for e in unsure):
                p["depends_on"] = [e["bill"] for e in unsure]
    return record


def replay(data, rules, choose=as_written):
    """Go through all bills in order. `choose` decides what an unsent bill is
    sent as: unchanged (as_written) or with a suggested fix (fixer.py)."""
    state = State()
    records = {}
    for bill in in_order(data):
        problems = checks.all_problems(bill, state, data, rules)
        record = snapshot(bill, problems, state, data, rules)
        counted = bill
        if bill["source"] == "past":
            paid = bill["status"] == "paid"            # the insurer's real answer
        else:
            counted, paid, extra = choose(bill, problems, state)
            record.update(extra)
        record["counted_as_paid"] = paid
        records[bill["id"]] = record
        state.remember(bill)
        if paid:
            state.count(counted, sure=bill["source"] == "past")
    return records


# ---- which reason label the insurer reports -------------------------------
# An insurer names only one problem per refusal, and no document says which.
# We learn it from past bills that broke two rules: the label the insurer
# reported "wins" over the other problems we found. This matters only for the
# label column of the predictions file; the app itself shows every problem.

LAST_RESORT = ["D07", "D08", "D01", "D09", "D10", "D04", "D05", "D06", "D02", "D03"]


def learn_label_order(past, records):
    wins = defaultdict(Counter)   # insurer -> {(winner, loser): times seen}
    for bill in past:
        found = {p["label"] for p in records[bill["id"]]["problems"]}
        if len(found) > 1 and bill["label"] in found:
            for other in found - {bill["label"]}:
                wins[bill["insurer"]][(bill["label"], other)] += 1
    return wins


def first_label(insurer, labels, wins):
    """Return (label, seen_before). seen_before is False when this pair of
    problems was never seen together and the answer had to be worked out."""
    labels = sorted(set(labels), key=LAST_RESORT.index)
    if len(labels) == 1:
        return labels[0], True
    own = wins.get(insurer, {})
    for a in labels:                                   # 1. seen directly
        if all((a, b) in own for b in labels if b != a):
            return a, True

    def beats(a, b, seen=()):                          # 2. A beat X and X beat B
        if (a, b) in own:
            return True
        return any(x == a and y not in seen and beats(y, b, seen + (a,)) for (x, y) in own)

    unbeaten = [a for a in labels if not any(beats(b, a) for b in labels if b != a)] or labels
    if len(unbeaten) == 1:
        return unbeaten[0], False
    everyone = Counter()                               # 3. what other insurers did
    for table in wins.values():
        everyone.update(table)

    def net_wins(a):
        return sum(everyone[(a, b)] - everyone[(b, a)] for b in unbeaten if b != a)

    return max(unbeaten, key=lambda a: (net_wins(a), -LAST_RESORT.index(a))), False


class Result:
    def __init__(self, records, wins):
        self.records = records
        self.wins = wins

    def __getitem__(self, bill_id):
        return self.records[bill_id]


def check_everything(data, rules, fixer=None):
    """The whole pipeline after cleaning. Returns, for every bill, the problems
    found, the verdict as written, the reason label and (unsent bills) a fix."""
    records = replay(data, rules, as_written)
    wins = learn_label_order(data.past, records)
    for bill in data.past + data.unsent:
        record = records[bill["id"]]
        labels = [p["label"] for p in record["problems"]]
        if labels:
            label, seen = first_label(bill["insurer"], labels, wins)
            record.update(verdict="denied", label=label, label_seen_before=seen)
        else:
            record.update(verdict="paid", label="", label_seen_before=True)

    if fixer:
        # A second pass in which each suggested fix is taken as accepted, so two
        # suggestions never promise the same leftover units.
        fixed = replay(data, rules, fixer)
        for bill in data.unsent:
            if "fix" in fixed[bill["id"]]:
                records[bill["id"]]["fix"] = fixed[bill["id"]]["fix"]
    return Result(records, wins)
