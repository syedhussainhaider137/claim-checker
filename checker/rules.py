"""Step 2: the rule list.

The rules live in rules.json, not in the code. Each rule has plain-words text,
the document it came from, and an on/off switch. This file only answers
questions such as "what is Northwind's deadline for a visit on this day?".

There are ten kinds of rule. Five apply to every insurer:
    verified_visit, approval_number_required, approval_must_fit, pot, no_duplicates
Five carry numbers that differ by insurer and can change with a bulletin:
    units_within_visit, sending_deadline, modifier, daily_limit, units_multiple

The app never writes to rules.json. Changing a rule means editing that file,
which is a job for whoever owns the rules, not for the person checking bills.
"""
import datetime as dt
import json


def squash(text):
    """'north wind H.P.' -> 'NORTHWINDHP': capitals, letters and digits only."""
    return "".join(ch for ch in text.upper() if ch.isalnum())


class Rules:
    def __init__(self, doc):
        self.doc = doc

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    # ---- insurers -------------------------------------------------------
    def insurer_names(self):
        """Every known spelling -> insurer ID. Used by the cleaning. Names are
        compared after squash(), so capitals, spaces and punctuation never matter."""
        names = {}
        for insurer_id, info in self.doc["insurers"].items():
            for spelling in [insurer_id, info["name"]] + info.get("also_written_as", []):
                names[squash(spelling)] = insurer_id
        return names

    def insurer_name(self, insurer_id):
        return self.doc["insurers"].get(insurer_id, {}).get("name", insurer_id)

    # ---- looking rules up -----------------------------------------------
    def all(self):
        return self.doc["rules"]

    def get(self, rule_id):
        for r in self.all():
            if r["id"] == rule_id:
                return r
        return None

    def active(self, kind, insurer):
        return [r for r in self.all()
                if r["on"] and r["kind"] == kind and r["insurer"] in ("all", insurer)]

    def one(self, kind, insurer):
        found = self.active(kind, insurer)
        return found[0] if found else None

    def _latest(self, rules, day):
        """Of the rules already in force on `day`, the one that started last."""
        in_force = [r for r in rules if not r.get("for_visits_from")
                    or dt.date.fromisoformat(r["for_visits_from"]) <= day]
        if not in_force:
            return None
        return max(in_force, key=lambda r: r.get("for_visits_from") or "")

    def deadline(self, insurer, visit_day):
        """The rule that sets how many days after the visit a bill may arrive.
        It is chosen by the visit date, not by the day the bill is sent."""
        return self._latest(self.active("sending_deadline", insurer), visit_day)

    def modifier_needed(self, insurer, service, visit_day):
        weekend = visit_day.weekday() >= 5
        fitting = [r for r in self.active("modifier", insurer)
                   if r["service"] == service
                   and (r["days"] == "every day"
                        or (r["days"] == "weekend" and weekend)
                        or (r["days"] == "weekday" and not weekend))]
        return self._latest(fitting, visit_day)

    def units_multiple(self, insurer, visit_day):
        return self._latest(self.active("units_multiple", insurer), visit_day)
