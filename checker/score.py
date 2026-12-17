"""Step 6: compare with the insurers' past answers.

This is how we know the rules are right: every past bill has the insurer's real
answer, so each rule can be scored. It is plain counting, no AI.

It also watches the refusals nobody can explain. A few bills that pass every
check are refused anyway. That share is normally 2% to 3% in a month. If it
goes above 5% for one insurer, a rule we do not know about has probably
started. That is the alarm.
"""
from collections import Counter, defaultdict
from statistics import median

ALARM_SHARE = 0.05     # above this share of unexplained refusals in a month, raise the alarm
ALARM_BILLS = 5        # ...but only with at least this many, so one bill in a quiet month is not an alarm


def scoreboard(data, result, rules):
    past = data.past
    n = len(past)
    right_status = right_label = 0
    by_insurer = defaultdict(lambda: [0, 0])     # insurer -> [bills, right]
    by_month = defaultdict(lambda: [0, 0])       # month sent -> [bills, right]
    said = Counter()                             # label -> the insurer reported it
    ours = Counter()                             # label -> we predicted it
    both = Counter()
    passing = defaultdict(lambda: [0, 0])        # (insurer, month) -> [pass every check, refused anyway]
    surprises = defaultdict(list)                # remark -> past bills refused with no problem found
    paid_against_us = []                         # we expected a refusal, the insurer paid

    for bill in past:
        record = result[bill["id"]]
        month = bill["sent"].strftime("%Y-%m")
        ok = record["verdict"] == bill["status"]
        right_status += ok
        right_label += ok and record["label"] == bill["label"]
        by_insurer[bill["insurer"]][0] += 1
        by_insurer[bill["insurer"]][1] += ok
        by_month[month][0] += 1
        by_month[month][1] += ok
        if bill["label"]:
            said[bill["label"]] += 1
        if record["label"]:
            ours[record["label"]] += 1
        if bill["label"] and bill["label"] == record["label"]:
            both[bill["label"]] += 1
        if not record["problems"]:
            passing[(bill["insurer"], month)][0] += 1
            if bill["status"] != "paid":
                passing[(bill["insurer"], month)][1] += 1
                surprises[bill["remark"]].append(bill)
        elif bill["status"] == "paid":
            paid_against_us.append(bill["id"])

    clean_total = sum(v[0] for v in passing.values())
    clean_refused = sum(v[1] for v in passing.values())

    # The alarm: an insurer-month where more than 5% of the bills that pass
    # every check were refused anyway.
    shares = [v[1] / v[0] for v in passing.values() if v[0] >= 30]
    usual = median(shares) if shares else 0.0
    watch = []
    for (insurer, month), (bills, refused) in sorted(passing.items()):
        share = refused / bills if bills else 0.0
        watch.append({"insurer": insurer, "month": month, "bills": bills, "refused": refused,
                      "share": share, "alarm": refused >= ALARM_BILLS and share > ALARM_SHARE})

    unexplained = []
    for remark, bills in sorted(surprises.items(), key=lambda kv: -len(kv[1])):
        insurers = Counter(b["insurer"] for b in bills)
        unexplained.append({
            "remark": remark, "count": len(bills), "insurers": dict(insurers),
            "first_visit_day": min(b["visit_day"] for b in bills).isoformat(),
            "units_examples": sorted({b["units"] for b in bills})[:12],
            "examples": [b["id"] for b in bills[:5]],
        })

    unsent = data.unsent
    asked = sum(b["amount"] for b in unsent)
    paid_as_sent = sum(b["amount"] for b in unsent if result[b["id"]]["verdict"] == "paid")
    heading = [b for b in unsent if result[b["id"]]["verdict"] != "paid"]
    fixable = [b for b in heading if result[b["id"]].get("fix", {}).get("works")]
    rescued = sum(result[b["id"]]["fix"]["pays"] for b in fixable)

    return {
        "past_bills": n,
        "right_status": right_status, "right_label": right_label,
        "wrong_status": n - right_status, "wrong_label": n - right_label,
        "by_insurer": [{"insurer": k, "name": rules.insurer_name(k), "bills": v[0], "right": v[1]}
                       for k, v in sorted(by_insurer.items())],
        "by_month": [{"month": k, "bills": v[0], "right": v[1]} for k, v in sorted(by_month.items())],
        "labels": [{"label": l, "insurer_said": said[l], "we_said": ours[l], "both": both[l]}
                   for l in sorted(set(said) | set(ours))],
        "pass_every_check": clean_total, "refused_anyway": clean_refused,
        "one_in": round(clean_total / clean_refused) if clean_refused else 0,
        "usual_share": usual, "watch": watch, "unexplained": unexplained,
        "paid_against_us": paid_against_us,
        "unsent": {
            "bills": len(unsent), "asked": asked,
            "fine_as_sent": len(unsent) - len(heading), "paid_as_sent": paid_as_sent,
            "heading_for_refusal": len(heading), "at_risk": sum(b["amount"] for b in heading),
            "fixable": len(fixable), "rescued": rescued,
            "by_label": dict(Counter(result[b["id"]]["label"] for b in heading).most_common()),
        },
    }
