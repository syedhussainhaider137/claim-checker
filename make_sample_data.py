#!/usr/bin/env python3
"""Make a small set of invented home-care bills, so the app can be run by anyone.

    python3 make_sample_data.py        writes the four CSV files into data/

Every patient, visit and bill here is random. About one bill in four gets one
planted mistake, and the "insurer's answer" is simply that mistake's label. So
a perfect score on this sample only shows that the checks find what was
planted. It says nothing about how well they would do on real bills.
"""
import csv
import datetime as dt
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data")
RATE = {"T1019": 6.10, "S5125": 5.40, "T1005": 4.80}          # dollars per 15-minute unit
SPELLINGS = {"PY01": ["NORTHWIND HP", "Northwind Health Plan"],
             "PY02": ["Harbor Medicaid", "HARBOR MEDICAID PLAN"],
             "PY03": ["SUMMIT CARE", "Summit Care Partners"]}
DEADLINE = {"PY01": 30, "PY02": 60, "PY03": 60}               # days; the sample stays inside these
REASONS = {
    "D01": "No verified visit", "D02": "Not enough units left on the approval",
    "D03": "Sent too late", "D04": "Wrong or missing modifier", "D05": "Duplicate bill",
    "D06": "Over the daily limit", "D07": "No approval number",
    "D08": "Approval does not cover this bill", "D09": "More units than the visit supports",
    "D10": "Not in whole hours",
}
PATIENTS, VISITS_EACH, SHARE_WRONG, SHARE_UNSENT = 60, 7, 0.25, 0.15


def main():
    rnd = random.Random(2026)
    approvals, visits, bills = [], [], []
    main_approval = {}

    def approve(patient, insurer, service, units):
        number = "AUTH%05d" % (20000 + len(approvals))
        approvals.append([number, patient, insurer, service, "2026-06-01", "2026-11-30", units])
        return number

    people = []
    for i in range(1, PATIENTS + 1):
        patient, insurer = "PT%04d" % i, rnd.choice(["PY01", "PY02", "PY03"])
        people.append((patient, insurer))
        main_approval[patient] = approve(patient, insurer, "T1019", 2000)

    for patient, insurer in people:
        days = rnd.sample(range(150), VISITS_EACH)
        for offset in sorted(days):
            day = dt.date(2026, 6, 10) + dt.timedelta(days=offset)
            hours = rnd.choice([2, 3, 4, 5])
            minutes, units, service = hours * 60 + rnd.randint(0, 6), hours * 4, "T1019"
            approval, status = main_approval[patient], "verified"
            sent = day + dt.timedelta(days=rnd.randint(3, 20))
            modifier = ""
            if insurer == "PY02":
                weekend = day.weekday() >= 5 and day >= dt.date(2026, 9, 1)
                modifier = "U3" if weekend else "U2"

            mistake = ""
            if rnd.random() < SHARE_WRONG:
                possible = ["D01", "D02", "D05", "D07", "D08", "D09"]
                possible += {"PY01": ["D03"], "PY02": ["D04", "D06"], "PY03": ["D03", "D10"]}[insurer]
                if insurer == "PY03" and day < dt.date(2026, 7, 1):
                    possible.remove("D10")
                mistake = rnd.choice(possible)
            if mistake == "D01":
                status = rnd.choice(["rejected", "manual_edit_pending"])
            elif mistake == "D02":                       # a separate, nearly empty approval
                service, modifier = "S5125", ""
                approval = approve(patient, insurer, service, units - 4)
            elif mistake == "D03":
                sent = day + dt.timedelta(days=DEADLINE[insurer] + rnd.randint(16, 30))
            elif mistake == "D04":
                modifier = "" if rnd.random() < 0.5 else ("U2" if modifier == "U3" else "U3")
            elif mistake == "D06":
                minutes, units = 9 * 60, 36
            elif mistake == "D07":
                approval = ""
            elif mistake == "D08":
                approval = main_approval[rnd.choice([p for p, _ in people if p != patient])]
            elif mistake == "D09":
                units += 4
            elif mistake == "D10":
                units -= 1

            start = dt.datetime.combine(day, dt.time(rnd.randint(7, 11), rnd.choice([0, 10, 25, 40])))
            end = start + dt.timedelta(minutes=minutes)
            visits.append(["V%06d" % (len(visits) + 1), "CG%04d" % rnd.randint(1, 40), patient, service,
                           start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"), status])
            bill = dict(agency="AG%03d" % rnd.randint(1, 5), insurer=insurer, patient=patient,
                        service=service, day=day, sent=sent, units=units, approval=approval, modifier=modifier)
            if mistake == "D05":                         # the same visit billed twice
                bills.append(dict(bill, label=""))
                bills.append(dict(bill, label="D05", sent=sent + dt.timedelta(days=3)))
            else:
                bills.append(dict(bill, label=mistake))

    # The latest bills have not been sent yet.
    bills.sort(key=lambda b: b["sent"])
    cut = int(len(bills) * (1 - SHARE_UNSENT))
    columns = ["claim_id", "agency_id", "payer", "patient_id", "service_code", "date_of_service",
               "submitted_date", "units", "auth_id", "modifier", "frequency_code", "original_claim_id",
               "billed_amount"]

    def messy_date(day):
        return day.strftime("%m/%d/%Y") if rnd.random() < 0.15 else day.isoformat()

    def messy_code(code):
        return rnd.choice([code.lower(), code + " ", " " + code]) if code and rnd.random() < 0.05 else code

    def row(number, b):
        payer = rnd.choice(SPELLINGS[b["insurer"]]) if rnd.random() < 0.25 else b["insurer"]
        return ["C%06d" % number, b["agency"], payer, b["patient"], messy_code(b["service"]), messy_date(b["day"]),
                messy_date(b["sent"]), b["units"], b["approval"], messy_code(b["modifier"]), "1", "",
                "%.2f" % (b["units"] * RATE[b["service"]])]

    past = []
    for n, b in enumerate(bills[:cut], start=1):
        r = row(n, b)
        past.append(r + (["denied", "0", b["label"], REASONS[b["label"]]] if b["label"] else ["paid", r[-1], "", ""]))
    past += [list(r) for r in rnd.sample(past, 4)]       # rows exported twice
    unsent = [row(n, b) for n, b in enumerate(bills[cut:], start=cut + 1)]

    def write(name, header, rows):
        with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([header] + rows)
        print("%-22s %4d rows" % (name, len(rows)))

    os.makedirs(OUT, exist_ok=True)
    write("claims_history.csv", columns + ["status", "paid_amount", "denial_code", "remark"], past)
    write("claims_to_check.csv", columns, unsent)
    write("authorizations.csv", ["auth_id", "patient_id", "payer_id", "service_code", "start_date", "end_date",
                                 "units_authorized"], approvals)
    write("evv_visits.csv", ["visit_id", "caregiver_id", "patient_id", "service_code", "clock_in", "clock_out",
                             "verification_status"], visits)


if __name__ == "__main__":
    main()
