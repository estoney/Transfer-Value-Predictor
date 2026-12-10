# Transfer Value Predictor

**Can a player's goals, assists, minutes, age, position, and league predict what he's worth on the transfer market?**

Football clubs regularly overpay for players, and every euro spent on one signing is a euro that can't go to the rest of the squad. This project builds a multiple linear regression model that estimates a player's market value from his on-field production and profile.

## Data

- **Player stats:** [FBref](https://fbref.com/), 2025–26 season (goals, assists, minutes, age, position)
- **Market values:** [Transfermarkt](https://www.transfermarkt.us/), 2025–26 season
- **Coverage:** Europe's top five leagues (Premier League, La Liga, Serie A, Bundesliga, Ligue 1)

The two sources are scraped and merged by player name and birth year with `build_transfer_dataset.py`. Goalkeepers are excluded, and players with fewer than 450 minutes (about five full matches) are dropped, leaving **1,762 outfield players**.

The dataset itself is not included in this repo because both sites restrict reusing their data. Running the scraper rebuilds it (see below).

## Approach

1. **Model 1:** market value (€ millions) on goals, assists, minutes, age, and position. R² 0.36, but the residuals showed non-constant variance and a strong right skew, and the model predicted negative values for 117 players.
2. **Fixes:** a Box-Cox transformation of market value (λ = 0.069), age centered at 25 plus age squared to capture the peak-then-decline pattern, and league indicators.
3. **Variable selection:** La Liga and Ligue 1 were not significantly different from the Bundesliga, so they were removed one at a time, leaving the Premier League and Serie A as the league effects.

## Results

| Metric | Value |
|---|---|
| Adjusted R² (final model) | 0.616 |
| Training MSE (75%, n = 1,322) | 0.768 |
| Test MSE (25%, n = 440) | 0.755 |

Training and test error are nearly identical, so the model is not overfitting. The biggest driver of value is league: a Premier League player is worth far more than an otherwise identical player elsewhere. Value peaks around age 25 and falls faster the older a player gets.

**Example:** for Enzo Fernández (24-year-old Premier League midfielder; 10 goals, 4 assists, 3,115 minutes in 2024–25), the model predicts about **€82.8 million**, below his €100 million Transfermarkt value. The model correctly flags him as a high-value player but misses what one season of league stats can't show: past seasons, European and international play, and competition between clubs.

## How to run it

1. Install the packages: `pip install -r requirements.txt`
2. Build the dataset: `python build_transfer_dataset.py` (scrapes all five leagues; this takes a while because the script pauses between requests). It writes `transfer_value_dataset.csv`.
3. Open `transfer_value_model.ipynb` in Jupyter or VS Code and run all cells.

If FBref blocks the scraper, save each league's FBref stats page from your browser as HTML into the project folder with the file names listed in `LOCAL_HTML` at the top of the script, and it will read those instead.

## Files

| File | What it does |
|---|---|
| `build_transfer_dataset.py` | Scrapes FBref and Transfermarkt, matches players across the two sites, and writes the dataset |
| `transfer_value_model.ipynb` | Exploratory analysis, both models, diagnostics, train/test assessment, and the Enzo Fernández prediction |
| `requirements.txt` | Python packages needed |

## Limitations

- One season of data, league matches only
- Market value depends on things not in the data, such as contract length, potential, and club demand
- Transfermarkt values are estimates, not actual transfer fees

## Author

Ethan Stonecipher, University of Kansas (BSAN 405, Fall 2026)

## License

The code is released under the MIT License (see LICENSE). FBref and Transfermarkt data stay subject to those sites' terms.
