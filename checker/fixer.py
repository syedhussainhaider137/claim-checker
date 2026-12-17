"""Step 5: suggest a fix.

The fixer does not know which rules clash with which. It changes ONE thing,
runs every check again, and repeats until the bill passes or nothing more can
be changed. So a fix can never quietly break another rule, and a rule added
later is respected without touching this file.

What it may change, in this order:
    * mark the bill as corrected, when it repeats a bill that was refused
    * the approval number, when another approval covers the visit
    * the modifier
    * the units: the largest number that passes every units check
What it cannot change: a missing or unverified visit, a missed deadline, a
bill that was already paid. For those it says what a person should do.

The fix is only a suggestion. A person approves it; nothing is sent from here.
"""
from . import checks


def make_fixer(data, rules):
    def cannot_be_fixed(found, bill, state):
        by_label = {p["label"]: p for p in found}
        if "D01" in by_label:
            state_of_visit = by_label["D01"].get("visit_state")
            if state_of_visit == "manual_edit_pending":
                return "The visit is waiting for a manual edit to be accepted. Send the bill once it is verified."
            if state_of_visit == "rejected":
                return "The visit record was rejected. It has to be put right before this can be billed."
            return "There is no visit record for this day. Do not send this bill."
        if "D03" in by_label:
            p = by_label["D03"]
            return ("Too late: its sending date is %d days after the visit and the limit is %d. "
                    "No change to the bill fixes this." % (p["days"], p["allowed"]))
        if "D05" in by_label:
            first = state.first_bill(bill)
            if first["source"] == "past" and first["status"] == "paid":
                return "Bill %s was already paid for this visit. Do not send this one." % first["id"]
            if first["source"] == "unsent":
                return "This repeats unsent bill %s. Send only one of them." % first["id"]
        return None

    def change_one_thing(found, bill, state):
        """Change the bill in place and describe the change, or return None."""
        labels = [p["label"] for p in found]
        if "D05" in labels:
            first = state.first_bill(bill)        # here the first bill was refused
            bill["corrected"], bill["original_id"] = True, first["id"]
            return "Send it as a corrected bill that points to %s." % first["id"]
        if "D07" in labels or "D08" in labels:
            for a in data.approvals_for.get((bill["patient"], bill["service"], bill["insurer"]), []):
                if a["start"] <= bill["visit_day"] <= a["end"] and a["id"] != bill["approval"]:
                    bill["approval"] = a["id"]
                    return "Use approval %s, which covers this patient, service and day." % a["id"]
            return None
        if "D04" in labels:
            needed = next(p["needed"] for p in found if p["label"] == "D04")
            bill["modifier"] = needed
            return "Set the modifier to %s." % needed
        # Only units problems are left: try the next lower number until all pass.
        for units in range(bill["units"] - 1, 0, -1):
            trial = dict(bill, units=units)
            still = checks.all_problems(trial, state, data, rules)
            if not any(p["label"] in checks.UNITS_LABELS for p in still):
                was, bill["units"] = bill["units"], units
                return "Ask for %d units instead of %d." % (units, was)
        return None

    def suggest(bill, problems, state):
        """Called by the replay for each unsent bill."""
        if not problems:
            return bill, True, {}
        rate = bill["amount"] / bill["units"] if bill["units"] else 0.0
        trial = dict(bill)
        steps = []
        for _ in range(8):
            found = checks.all_problems(trial, state, data, rules)
            if not found:
                fix = {"works": True, "steps": steps, "units": trial["units"],
                       "pays": round(trial["units"] * rate, 2)}
                return trial, True, {"fix": fix}
            advice = cannot_be_fixed(found, trial, state)
            if not advice:
                step = change_one_thing(found, trial, state)
                if step:
                    steps.append(step)
                    continue
                labels = [p["label"] for p in found]
                if "D07" in labels or "D08" in labels:
                    advice = "No approval covers this patient, service and day. Ask the insurer for one."
                elif "D02" in labels:
                    advice = "The approval has no units left. Ask the insurer for a new approval."
                elif "D06" in labels:
                    advice = "The daily limit for this patient is already used up."
                else:
                    advice = "No number of units passes every check."
            return bill, False, {"fix": {"works": False, "steps": steps, "advice": advice}}
        return bill, False, {"fix": {"works": False, "steps": steps, "advice": "Needs a person to look."}}

    return suggest
