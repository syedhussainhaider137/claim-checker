#!/usr/bin/env python3
"""Claim checker: will the insurer pay this bill, and if not, why and what fixes it?

    python app.py serve               open the demo page in a browser
    python app.py score               how well the rules match the insurers' past answers
    python app.py cleaning            what was messy in the files, and what each fix is worth
    python app.py predict             write predictions.csv for the unsent bills
    python app.py bill C000400        explain one bill: checks, verdict, suggested fix

Everything is plain code. It needs no internet, no installs and no AI to run.
"""
import argparse
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # so "import checker" works however this file is started

from checker import clean, fixer, replay, score            # noqa: E402
from checker.rules import Rules                            # noqa: E402


def load(args, skip=(), uploads=()):
    if not os.path.exists(os.path.join(args.data, "claims_history.csv")):
        sys.exit("No data yet. Run this first: python3 make_sample_data.py")
    rules = Rules.load(args.rules)
    data = clean.load(args.data, rules.insurer_names(), skip, uploads)
    return data, rules


def check(data, rules):
    return replay.check_everything(data, rules, fixer.make_fixer(data, rules))


def pct(part, whole):
    return "%.1f%%" % (100.0 * part / whole) if whole else "-"


def cmd_score(args):
    data, rules = load(args)
    result = check(data, rules)
    board = score.scoreboard(data, result, rules)
    r = data.report
    print("CLEANING")
    print("  bills read: %d past, %d unsent" % (r["past_bills"], r["unsent_bills"]))
    print("  repeated rows removed: %d" % r["repeated_rows_removed"])
    print("  bills with a slash date: %d" % r["slash_dates"])
    print("  insurer names mapped to an ID: %d" % r["insurer_names_mapped"])
    print("  service codes tidied: %d | modifiers tidied: %d" % (r["service_codes_tidied"], r["modifiers_tidied"]))
    print("  left for a person: %d" % len(r["needs_a_person"]))
    for line in r["needs_a_person"][:10]:
        print("    - " + line)
    n = board["past_bills"]
    print("\nHOW WELL THE RULES MATCH THE PAST ANSWERS (%d bills)" % n)
    print("  paid or refused right:   %d (%s)" % (board["right_status"], pct(board["right_status"], n)))
    print("  reason label also right: %d (%s)" % (board["right_label"], pct(board["right_label"], n)))
    print("  bills that pass every check but were refused anyway: %d of %d%s"
          % (board["refused_anyway"], board["pass_every_check"],
             " (about 1 in %d)" % board["one_in"] if board["one_in"] else ""))
    for row in board["by_insurer"]:
        print("    %-22s %4d bills  %s right" % (row["name"], row["bills"], pct(row["right"], row["bills"])))
    print("\n  label  insurer said  we said  both")
    for row in board["labels"]:
        print("  %-5s  %12d  %7d  %4d" % (row["label"], row["insurer_said"], row["we_said"], row["both"]))
    print("\nREFUSALS NO RULE EXPLAINS")
    for u in board["unexplained"]:
        print("  %3d x  %s" % (u["count"], u["remark"]))
    alarms = [w for w in board["watch"] if w["alarm"]]
    print("  alarm: " + ("none" if not alarms else ", ".join(
        "%s %s (%d of %d)" % (rules.insurer_name(w["insurer"]), w["month"], w["refused"], w["bills"]) for w in alarms)))
    u = board["unsent"]
    print("\nTHE UNSENT BILLS (%d, asking $%s)" % (u["bills"], format(u["asked"], ",.0f")))
    print("  fine as sent: %d" % u["fine_as_sent"])
    print("  heading for refusal: %d (worth $%s)  %s" % (u["heading_for_refusal"], format(u["at_risk"], ",.0f"), u["by_label"]))
    print("  can be fixed before sending: %d (would be paid $%s)" % (u["fixable"], format(u["rescued"], ",.0f")))


def cmd_predict(args):
    data, rules = load(args)
    result = check(data, rules)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "status", "denial_code"])
        for bill in data.unsent:                       # same order as the input file
            record = result[bill["id"]]
            w.writerow([bill["id"], record["verdict"], record["label"]])
    print("Wrote %d predictions to %s" % (len(data.unsent), args.out))


def explain(bill, record, rules):
    lines = ["%s  %s  patient %s  %s  visit %s  %s %s  %d units  $%.2f"
             % (bill["id"], rules.insurer_name(bill["insurer"]), bill["patient"], bill["service"],
                bill["visit_day"], "sent" if bill["source"] == "past" else "to be sent", bill["sent"],
                bill["units"], bill["amount"])]
    if bill["source"] == "past":
        lines.append("Insurer's answer: %s %s  %s" % (bill["status"], bill["label"], bill["remark"]))
    if not record["problems"]:
        lines.append("Our call: paid. Passes every check.")
    else:
        lines.append("Our call: refused, label %s%s" % (
            record["label"], "" if record["label_seen_before"] else " (this pair of problems was never seen together)"))
        for p in record["problems"]:
            rule = rules.get(p["rule"])
            lines.append("  - %s  %s" % (p["label"], p["why"]))
            lines.append("          rule: %s  [%s]" % (rule["text"], rule["source"]))
            if p.get("depends_on"):
                lines.append("          would fit if these unsent bills ahead of it are refused: " + ", ".join(p["depends_on"]))
    fix = record.get("fix")
    if fix:
        for step in fix["steps"]:
            lines.append("  fix: " + step)
        lines.append("  after the fix: passes every check, pays $%.2f" % fix["pays"] if fix["works"]
                     else "  cannot be fixed by changing the bill: " + fix["advice"])
    return "\n".join(lines)


def cmd_bill(args):
    data, rules = load(args)
    result = check(data, rules)
    for bill_id in args.ids:
        bill = data.bill(bill_id)
        print(explain(bill, result[bill_id], rules) if bill else "No bill with ID %s" % bill_id)
        print()


def cmd_cleaning(args):
    data, rules = load(args)
    r = data.report
    base = score.scoreboard(data, check(data, rules), rules)
    print("WHAT WAS MESSY, AND THE FIX")
    print("\n1. Dates: %d bills have a month/day/year date. A dash means year-month-day," % r["slash_dates"])
    print("   a slash means month/day/year, anything else stops the program.")
    for e in r["examples"]["dates"]:
        print("     %s  %-12r -> %s" % (e["bill"], e["before"], e["after"]))
    print("\n2. Insurer names: %d bills name the insurer instead of using its ID." % r["insurer_names_mapped"])
    for sp in r["spellings"]:
        print("     %-24r -> %s  (%d bills)" % (sp["written"], sp["read_as"], sp["bills"]))
    print("\n3. Codes: %d service codes and %d modifiers had spaces or small letters." % (r["service_codes_tidied"], r["modifiers_tidied"]))
    for e in r["examples"]["codes"][:2] + r["examples"]["modifiers"][:3]:
        print("     %s  %-8r -> %r" % (e["bill"], e["before"], e["after"]))
    print("\n4. Repeated rows: %d rows appear twice with every column identical. One copy is kept." % r["repeated_rows_removed"])
    print("     for example " + ", ".join(e["bill"] for e in r["examples"]["repeats"]))
    print("\nLeft for a person: %d" % len(r["needs_a_person"]))
    print("\nWHAT EACH FIX IS WORTH (past bills predicted wrong)")
    print("  with every fix:            %4d of %d" % (base["wrong_status"], base["past_bills"]))
    for step, name in clean.STEPS.items():
        d, ru = load(args, skip=[step])
        b = score.scoreboard(d, check(d, ru), ru)
        print("  without %-18s %4d of %d" % (name.lower() + ":", b["wrong_status"], b["past_bills"]))
    print("  without the date fix:      cannot run, %d bills would be unreadable" % r["slash_dates"])


def cmd_serve(args):
    from checker import web
    web.serve(args, check)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default=os.path.join(HERE, "data"), help="folder with the four CSV files")
    parser.add_argument("--rules", default=os.path.join(HERE, "rules.json"), help="the rule list")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("score").set_defaults(run=cmd_score)
    p = sub.add_parser("predict")
    p.add_argument("--out", default=os.path.join(HERE, "predictions.csv"))
    p.set_defaults(run=cmd_predict)
    p = sub.add_parser("bill")
    p.add_argument("ids", nargs="+")
    p.set_defaults(run=cmd_bill)
    sub.add_parser("cleaning").set_defaults(run=cmd_cleaning)
    p = sub.add_parser("serve")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(run=cmd_serve)
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return
    args.run(args)


if __name__ == "__main__":
    main()
