# Claim checker

Before a US home-care bill is sent to an insurer, this tells the billing team three things: will it be paid, if not why, and what is the smallest change that gets it paid.

It started as a take-home exercise meant to take two to four hours. I kept going for about three days, and this is where it ended up.

![How it is built](docs/design_sketch.png)

## The idea

I used AI (Claude Code) to do the thinking once: explore the data, read the insurers' documents and work out the rules. The app that checks bills is plain Python. It is free to run, gives the same answer every time, and every refusal it predicts points to a named rule and where that rule came from.

## Run it

Needs Python 3.9 or newer. Nothing to install, no internet, no API key.

```bash
python3 make_sample_data.py   # makes a small set of invented bills in data/
python3 app.py serve          # the page, at http://127.0.0.1:8765
python3 app.py score          # how well the rules match the insurers' past answers
python3 app.py cleaning       # what was messy in the files, and what each fix is worth
python3 app.py bill C000400   # explains one bill: checks, verdict, suggested fix
```

## What it does

1. **Cleans the files** (`checker/clean.py`). Two date formats, several spellings of each insurer, stray spaces in codes, rows exported twice. Nothing is guessed: what it cannot read goes to a person.
2. **Keeps the rules as a list** (`rules.json`). Fifteen rules in plain words, each with its source. No insurer is hard-coded.
3. **Runs ten checks on every bill** (`checker/checks.py`) and reports every problem, not only the first. Three checks depend on earlier bills, so bills are replayed in the order they were sent (`checker/replay.py`).
4. **Suggests a fix** (`checker/fixer.py`). It changes one thing, runs every check again, and repeats. A person approves the fix; nothing is sent from here.
5. **Scores itself against past answers** (`checker/score.py`) and watches for refusals no rule explains, which is the sign that an insurer has changed a rule.

The page (`checker/web.py`, `checker/page.html`) shows all of this. New bills can be uploaded as a CSV, and any rule or cleaning fix can be switched off to see what it is worth.

## How well it works

On the exercise's own data, 3,830 past bills from an invented company:

| | |
|---|---|
| Paid or refused, predicted right | 3,759 (98.1%) |
| Reason also right | 3,745 (97.8%) |
| Passed every check but refused anyway | 71, about 1 in 39 |

Read these as a best case. The data was made up, and two of the things I learned from it (one insurer's whole-hours rule, and which reason an insurer reports when two apply) were scored on the same bills.

Cleaning mattered more than any single rule. Without the insurer-name fix, 712 past bills would have been predicted wrong instead of 71.

**That data is not in this repository**, because it belongs to the firm that set the exercise. `make_sample_data.py` makes invented bills in the same layout, with planted mistakes. The checks find all of them, which only shows that the code does what it should.

## Where AI was used

| Step | How |
|---|---|
| Exploring the data, finding what was messy | AI, checked by counting |
| Turning the insurers' documents into rules | AI, then every rule scored on the past bills |
| Finding a rule no document had | AI and counting: the refusal remarks pointed to it |
| Writing the code | AI, working through the problems with me one at a time. I decided the approach |
| Checking a bill, suggesting a fix, scoring | Plain code. No AI runs in the app |

## What I would do next

- **New rules.** When a bulletin arrives, or a refusal no rule explains, an AI reads it and proposes a rule. The rule is scored on past bills, and a person approves it.
- **A fairer test.** Find the rules from the early months only, then score the later months.
- **Answers coming back.** Record each insurer's answer and compare it with what was expected.
