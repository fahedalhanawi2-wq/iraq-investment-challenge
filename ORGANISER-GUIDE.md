# Organiser's weekly checklist

## Before the challenge

- [ ] Edit `data/challenge.toml`: dates, number of weeks, starting cash, school names, weights, rules and penalties. Set `dates_confirmed = true` once the dates are fixed.
- [ ] Replace `data/teams.csv` with the real teams. Keep `show_members = false` unless the schools agree to publish student names.
- [ ] Empty `portfolio_values.csv`, `holdings.csv` and `thesis_scores.csv` down to their header rows.
- [ ] Set `sample_data = false` and `status = "running"`.
- [ ] Run `python -m iic check`, then `python -m iic build`, and open `docs/index.html`.
- [ ] Agree with the judges how the thesis rubric will be marked, and when the thesis is due.

## Every week, on valuation day

- [ ] Read each team's portfolio value off the simulator and add one row per team to `portfolio_values.csv`.
- [ ] Add each team's holdings and weights to `holdings.csv` (one row per stock, plus `CASH`).
- [ ] Run `python -m iic check`. Fix anything it reports and read the flags it lists.
- [ ] Run `python -m iic build` and publish the `docs/` folder.
- [ ] If a team asks why it lost points, run `python -m iic explain TEAM_ID` and send them the output.

## After the final week

- [ ] Enter the judges' scores in `thesis_scores.csv`, one row per judge per team.
- [ ] Run `check` and look at the theses flagged "judges differ"; ask the judges to discuss those.
- [ ] Set `status = "finished"`, run `build`, and publish.
- [ ] Keep a copy of the `data/` folder as the record of the result.
