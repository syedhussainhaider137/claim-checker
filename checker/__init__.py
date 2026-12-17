"""Claim checker: tells a billing team, before a bill is sent, whether the
insurer will pay it, why not, and the smallest change that gets it paid.

Read the files in this order:
    clean.py    1. clean the messy files
    rules.py    2. the rule list (what each insurer checks)
    checks.py   3. the ten checks on one bill
    replay.py   4. run every bill in the order it was sent
    fixer.py    5. suggest a fix: change one thing, check again
    score.py    6. compare with the insurers' past answers
    web.py      7. the demo page

No AI runs inside this app. AI was used to build it and to work out the rules;
checking a bill is plain code.
"""
