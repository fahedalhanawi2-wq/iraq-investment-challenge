# Iraq Investment Challenge: scoring kit

A scoring engine and a bilingual leaderboard for an inter-school stock market competition.

**The challenge is a proposal. It has not been held.** It was proposed as an outreach project of my school's student organization: teams of two from schools in Baghdad, Erbil and Sulaymaniyah trade a simulated portfolio on the Investopedia Simulator, write an investment thesis and follow a set of risk rules. This repository is the part an organiser needs to run it fairly. Every team, school and result in it is invented sample data, and the page says so at the top.

**[See the sample leaderboard](https://fahedalhanawi2-wq.github.io/iraq-investment-challenge/)**

[![tests](https://github.com/fahedalhanawi2-wq/iraq-investment-challenge/actions/workflows/ci.yml/badge.svg)](https://github.com/fahedalhanawi2-wq/iraq-investment-challenge/actions/workflows/ci.yml)

![The sample leaderboard](docs/screenshot.png)

## Why not rank by return

A team that puts everything into one stock can top a ranking by return and still have invested badly. Ten weeks is short enough for luck to decide such a ranking. So the score looks at three things, and the largest share goes to return earned per unit of risk.

In the sample data, Moonshot Club made 11.5% and Steady Hands 6.5%. Moonshot Club's portfolio fell 11.8% from its peak at one point; Steady Hands' fell 1.7%. Steady Hands is ranked 1st and Moonshot Club 7th of 12.

## How a team is scored

| Part | Default weight | Measured by |
|---|---:|---|
| Risk-adjusted performance | 40% | Sharpe ratio of weekly returns |
| Total return | 30% | Change from starting cash to the latest weekly value |
| Investment thesis | 30% | Judges' rubric: clarity, evidence, awareness of risk, reflection (1 to 5 each) |

```
weekly return      = value this week ÷ value last week − 1
volatility         = sample standard deviation of weekly returns × √52
Sharpe ratio       = (mean weekly return − weekly safe rate) ÷ standard deviation of weekly returns × √52
max drawdown       = the deepest fall from a peak to a later low
composite (0-100)  = 40 × rank(Sharpe) + 30 × rank(return) + 30 × rank(thesis) − penalties
```

Each part is turned into a percentile rank within the field (0 for the lowest team, 100 for the highest, ties share the middle), so that a Sharpe ratio, a return and a rubric score can be added up. Teams level on points are separated by the smaller maximum drawdown.

A Sharpe ratio worked out from ten weekly returns is noisy, and the page says so. It is not scored before week 4, and a team whose weekly returns are all identical has no Sharpe ratio.

### Rules checked every week

| Rule | Default | Penalty |
|---|---|---|
| No single stock above a share of the portfolio | 25% (2 points of drift allowed) | 2 points per week in breach |
| A minimum number of different stocks | 5 | 2 points per week in breach |
| Cash may not sit idle | not above 50% for more than 2 weeks running | 1 point per extra week |
| A weekly value is recorded | every week | 1 point per missed week |

Rules are not checked in the first week, and a team never loses more than 15 points. Every number here is a default in `data/challenge.toml` for the organisers to change.

## Using it

Python 3.11 or later. Nothing to install: the engine uses the standard library only.

```bash
python -m iic check          # validate the spreadsheets and list every flag
python -m iic build          # write docs/index.html and docs/data/leaderboard.json
python -m iic explain T01    # one team's score, step by step
```

The inputs are four CSV files and one settings file in `data/`:

| File | Columns |
|---|---|
| `teams.csv` | `team_id, team_name, school, members` |
| `portfolio_values.csv` | `team_id, date, value`: one row per team per week, read off the simulator |
| `holdings.csv` (optional) | `team_id, date, ticker, weight`: needed for the position rules |
| `thesis_scores.csv` | `team_id, judge, clarity, evidence, risk, reflection` |
| `challenge.toml` | name, dates, weeks, starting cash, schools, weights, rules, penalties |

`check` explains problems in plain words (a value that is not a number, a team that is not in `teams.csv`, a date outside the challenge, weights that do not add up to 1) and names the file and row.

[`ORGANISER-GUIDE.md`](ORGANISER-GUIDE.md) is a one-page weekly checklist.

## The page

`build` writes one static page in English and Arabic: the standings with each team's weekly sparkline, a breakdown of why each team holds its rank, the scoring explained with a worked example from the data, and the rules as set in `challenge.toml`. It sorts by any column, filters by school, mirrors for Arabic and reads fine with JavaScript off. While `sample_data = true` or `status = "proposal"` it carries a notice saying so.

The language switch is [daad](https://github.com/fahedalhanawi2-wq/daad). Fonts are self-hosted and the page makes no external requests.

## Tests

```bash
pip install pytest
pytest          # 17 tests
```

The metrics are checked against series worked out by hand; the ranking, the rule penalties, the validation messages and the build are checked on the sample data. `scripts/make_sample_data.py` regenerates the sample from a fixed seed.

## Limits

- Weekly values only. Anything that happens between two readings is invisible.
- Values and holdings are typed in from the simulator by hand, so a typing mistake is a scoring mistake. `check` catches the impossible ones only.
- Ten weeks cannot tell skill from luck. That is why the thesis carries 30% and why the page warns about the Sharpe ratio.
- The percentile ranks depend on who else is in the field: the same portfolio scores differently in a different year.

## Licence

MIT. Fonts are under the SIL Open Font License.

Built by Fahed Alhanawi with Claude Code as a pair programmer; the commit history records the co-authorship.
