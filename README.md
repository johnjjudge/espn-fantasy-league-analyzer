# ESPN Fantasy League Analyzer

Export ESPN Fantasy Football league data to CSV and generate lightweight analyses (draft value + start/sit efficiency) for deeper offline analysis.

**Owner / Creator:** John Judge

> ⚠️ **Disclaimer:** This project is not affiliated with ESPN. It uses the third-party `espn-api` Python library and requires your ESPN authentication cookies to access private leagues.

---

## What this project does

This tool connects to an ESPN Fantasy Football league and exports season-level data to `data_out/` as CSVs.

### Exported CSVs (per season)
- `draft_results_<year>.csv`
- `standings_<year>.csv`
- `weekly_boxscores_<year>.csv`
- `weekly_rosters_<year>.csv`
- `weekly_schedule_strength_<year>.csv`
- (Optional) `activity_log_<year>.csv` *(if ESPN exposes activity for that season; otherwise it is skipped with a warning)*

### Analyses
- `draft_analysis_<year>.csv` + `draft_summary_<year>.csv`
- `start_sit_efficiency_<year>.csv`
- `start_sit_efficiency_manager_summary_<year>.csv`
- `start_sit_efficiency_weekly_rank_<year>.csv`
- `start_sit_efficiency_manager_summary_all_years.csv`
- `start_sit_efficiency_manager_rollup_all_years.csv`

---

## Requirements

- **Python 3.10+** recommended
- An ESPN Fantasy Football league:
  - `LEAGUE_ID`
  - `ESPN_S2` and `SWID` cookies (for private leagues)

## League lineup settings (optional)

Defaults are: 1 QB, 2 RB, 3 WR, 1 TE, 1 FLEX, 1 DST, 1 K, 6 BENCH, 0 IR.

You can override lineup settings via environment variables:

- `LINEUP_QB`, `LINEUP_RB`, `LINEUP_WR`, `LINEUP_TE`
- `LINEUP_FLEX`, `LINEUP_DST`, `LINEUP_K`
- `LINEUP_BENCH`, `LINEUP_IR`
- `FLEX_POSITIONS` (comma-separated, defaults to `RB,WR,TE`)

---

## Getting your ESPN cookies (ESPN_S2 and SWID)

You can retrieve these from your browser after logging into ESPN:

1. Log in to ESPN in your browser.
2. Open Developer Tools → **Application** (Chrome/Edge) or **Storage** (Firefox).
3. Find cookies for an ESPN domain (commonly `fantasy.espn.com` or `espn.com`).
4. Copy:
   - `espn_s2` (often shown as `ESPN_S2`)
   - `SWID` (often in braces like `{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}`)

---

## Setup (Windows / macOS / Linux)

### 1) Clone the repo

```bash
git clone <your-repo-url>
cd espn-fantasy-league-analyzer
```

### 2) Create a virtual environment

Pick the command that matches your OS.

#### macOS / Linux
```bash
python3 -m venv .venv
```

#### Windows (PowerShell)
```powershell
py -m venv .venv
```

#### Windows (cmd.exe)
```bat
py -m venv .venv
```

> If `py` isn’t available on Windows, try `python -m venv .venv`.

### 3) Activate the virtual environment

#### macOS / Linux (bash/zsh)
```bash
source .venv/bin/activate
```

#### Windows (PowerShell)
```powershell
.\.venv\Scripts\Activate.ps1
```

#### Windows (cmd.exe)
```bat
.\.venv\Scripts\activate.bat
```

Verify you're using the venv Python:

#### macOS / Linux
```bash
which python
python --version
```

#### Windows (PowerShell / cmd)
```powershell
where python
python --version
```

You should see a path inside the project directory that includes `.venv`.

### 4) Upgrade pip (recommended)

#### macOS / Linux / Windows
```bash
python -m pip install --upgrade pip
```

### 5) Install the project (this creates the `ffdata` command)

> **Important:** Installing dependencies alone is NOT enough.  
> You must install the package so the CLI entrypoint (`ffdata`) is created.

```bash
pip install -e .
```

Verify the CLI is available:

```bash
ffdata --help
```

If `ffdata` is still “command not found”:
- Make sure your venv is activated.
- On macOS/Linux, refresh your shell command cache:
  ```bash
  hash -r
  ```
- On Windows, close/reopen the terminal, re-activate the venv, and try again.

---

## Configuration

This project reads configuration from environment variables. The easiest approach is to use a `.env` file in the repo root.

### 1) Create your `.env`

> Note: `.env.example` is a **dotfile** and may be hidden in some file explorers.
> A non-dot copy (`env.example`) is included as well.

#### macOS / Linux
```bash
cp .env.example .env
```

#### Windows (PowerShell)
```powershell
Copy-Item .env.example .env
```

#### Windows (cmd.exe)
```bat
copy .env.example .env
```

### 2) Edit `.env` and fill in values

Required:
- `LEAGUE_ID`
- `ESPN_S2`
- `SWID`

Optional:
- `YEARS` (comma-separated, e.g. `2022,2023,2024`)
- `DATA_OUT_DIR` (default: `data_out`)

Example:

```env
LEAGUE_ID=123456789
ESPN_S2=your_long_espn_s2_cookie_value
SWID={YOUR-SWID-GUID-HERE}
YEARS=2022,2023,2024
DATA_OUT_DIR=data_out
```

---

## Usage

### Export raw league data (all seasons in `YEARS`)
```bash
ffdata export
```

### Export + attempt activity feed
```bash
ffdata export --include-activity
```

If ESPN does not expose activity for a given season, you’ll see a warning and the tool will continue.

### Draft analysis
```bash
ffdata analyze-draft --year 2024
```

### Start/sit efficiency
```bash
ffdata start-sit --year 2024
```

### Replace manager names in CSV outputs
```bash
ffdata replace-managers --manager-map manager_map.json
```

### Run everything end-to-end
```bash
ffdata run-all --manager-map manager_map.json
```

Include activity attempts:
```bash
ffdata run-all --include-activity --manager-map manager_map.json
```

---

## Output directory

All output files are written to `data_out/` by default (configurable via `DATA_OUT_DIR`).

---

## Troubleshooting

### `ffdata: command not found`
- Ensure the virtual environment is activated.
- Ensure you installed the project:
  ```bash
  pip install -e .
  ```
- Try:
  - macOS/Linux: `hash -r`
  - Windows: restart terminal and re-activate `.venv`

### “League does not exist” when using `--include-activity`
This is usually a misleading error from the upstream library when ESPN does not expose the activity feed endpoint for historical seasons. The tool will skip activity export for that season and continue.

### Private league access issues
Double-check your `.env` values:
- `ESPN_S2` is long and easy to truncate
- `SWID` often includes curly braces `{}` and must be copied exactly

---

## License

MIT (see `LICENSE`).
