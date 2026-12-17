"""Step 3: the ten checks on one bill.

Each check asks one question the insurer asks. A failed check returns a
"problem": the insurer's reason label (D01 to D10), the rule it broke, and a
sentence with the actual numbers.

Seven checks need only the bill, the visit records and the approvals:
    D01 verified visit      D09 units within visit time   D07 approval number
    D08 approval fits       D03 sent in time              D04 modifier
    D10 whole hours (Summit)
Three need the bills that come before this one (see replay.py):
    D05 duplicate           D02 units left on the approval   D06 daily limit

All problems are returned, not only the first. The insurer names one problem
per refusal, so a bill with two problems would otherwise be refused twice.
"""

UNITS_LABELS = ("D09", "D02", "D06", "D10")   # the problems a smaller ask can fix


def problem(label, rule, why, **numbers):
    p = {"label": label, "rule": rule["id"], "why": why}
    p.update(numbers)
    return p


def verified_visits(bill, data):
    visits = data.visits_on.get((bill["patient"], bill["service"], bill["visit_day"]), [])
    return [v for v in visits if v["status"] == "verified"]


def units_supported(minutes, round_up_from):
    """15 minutes is one unit. round_up_from=8 is Northwind's 8-minute rule;
    0 means only complete units count."""
    units = minutes // 15
    if round_up_from and minutes % 15 >= round_up_from:
        units += 1
    return units


def approval_that_fits(bill, data):
    """The approval on the bill, or None if it is missing or does not fit."""
    a = data.approvals.get(bill["approval"])
    if (a and a["patient"] == bill["patient"] and a["service"] == bill["service"]
            and a["insurer"] == bill["insurer"] and a["start"] <= bill["visit_day"] <= a["end"]):
        return a
    return None


def alone(bill, data, rules):
    """The seven checks that need no other bill."""
    found = []
    insurer = bill["insurer"]

    # D01: did the visit happen? Only "verified" visits count.
    rule = rules.one("verified_visit", insurer)
    visits = data.visits_on.get((bill["patient"], bill["service"], bill["visit_day"]), [])
    verified = [v for v in visits if v["status"] == "verified"]
    if rule and not verified:
        if visits:
            why = "The visit record is '%s', not verified." % visits[0]["status"].replace("_", " ")
            state = visits[0]["status"]
        else:
            why = "No visit record for this patient, service and day."
            state = "none"
        found.append(problem("D01", rule, why, visit_state=state))

    # D09: do the units match the visit time? Asking for less is allowed.
    rule = rules.one("units_within_visit", insurer)
    if rule and verified:
        minutes = sum(v["minutes"] for v in verified)   # several visits in a day are added
        supported = units_supported(minutes, rule["round_up_from_minutes"])
        if bill["units"] > supported:
            found.append(problem(
                "D09", rule,
                "Asks for %d units; the verified visit of %d minutes supports %d."
                % (bill["units"], minutes, supported), supported=supported))

    # D07 and D08: is there an approval, and does it fit this bill?
    if not bill["approval"]:
        rule = rules.one("approval_number_required", insurer)
        if rule:
            found.append(problem("D07", rule, "The bill has no approval number."))
    elif not approval_that_fits(bill, data):
        rule = rules.one("approval_must_fit", insurer)
        if rule:
            a = data.approvals.get(bill["approval"])
            if not a:
                why = "Approval %s is not in the approvals file." % bill["approval"]
            elif a["patient"] != bill["patient"]:
                why = "Approval %s belongs to another patient." % a["id"]
            elif a["service"] != bill["service"]:
                why = "Approval %s is for service %s, not %s." % (a["id"], a["service"], bill["service"])
            elif a["insurer"] != insurer:
                why = "Approval %s is with another insurer." % a["id"]
            else:
                why = "Approval %s covers %s to %s, not the visit date." % (a["id"], a["start"], a["end"])
            found.append(problem("D08", rule, why))

    # D03: was it sent in time? The limit depends on the visit date.
    rule = rules.deadline(insurer, bill["visit_day"])
    if rule:
        days = (bill["sent"] - bill["visit_day"]).days
        if days > rule["days_allowed"]:
            found.append(problem(
                "D03", rule, "Its sending date is %d days after the visit; the limit is %d."
                % (days, rule["days_allowed"]), days=days, allowed=rule["days_allowed"]))

    # D04: is the modifier the one this insurer wants for this service and day?
    rule = rules.modifier_needed(insurer, bill["service"], bill["visit_day"])
    if rule and bill["modifier"] != rule["modifier"]:
        found.append(problem(
            "D04", rule, "%s needs modifier %s here; the bill has %s."
            % (bill["service"], rule["modifier"], bill["modifier"] or "none"),
            needed=rule["modifier"]))

    # D10: whole hours only (Summit's contract amendment).
    rule = rules.units_multiple(insurer, bill["visit_day"])
    if rule and bill["units"] % rule["multiple"]:
        found.append(problem(
            "D10", rule, "%d units is not a multiple of %d."
            % (bill["units"], rule["multiple"]), multiple=rule["multiple"]))
    return found


def with_others(bill, state, data, rules):
    """The three checks that depend on bills sent earlier. `state` holds those bills."""
    found = []
    insurer = bill["insurer"]

    # D05: a second NEW bill for the same visit. A corrected bill is exempt.
    rule = rules.one("no_duplicates", insurer)
    first = state.first_bill(bill)
    if rule and first and not bill["corrected"]:
        found.append(problem(
            "D05", rule, "Bill %s is for the same patient, service and day."
            % first["id"], first=first["id"]))

    # D02: are there enough units left on the approval?
    rule = rules.one("pot", insurer)
    approval = approval_that_fits(bill, data)
    if rule and approval:
        left = approval["units"] - state.pot_used(approval["id"])
        if bill["units"] > left:
            found.append(problem(
                "D02", rule, "Asks for %d units; approval %s has %d left of %d."
                % (bill["units"], approval["id"], left, approval["units"]), left=left))

    # D06: the insurer's daily limit per patient, all services together.
    rule = rules.one("daily_limit", insurer)
    if rule:
        left = rule["max_units"] - state.day_used(bill["patient"], bill["visit_day"])
        if bill["units"] > left:
            found.append(problem(
                "D06", rule, "Asks for %d units; the daily limit is %d and %d are already paid for this patient."
                % (bill["units"], rule["max_units"], rule["max_units"] - left), left=left))
    return found


def all_problems(bill, state, data, rules):
    return alone(bill, data, rules) + with_others(bill, state, data, rules)
