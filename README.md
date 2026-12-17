# Sounding Collector (KC / Olathe)

At every balloon time (00Z and 12Z), this script saves:

- **Observed sounding** from Topeka (KTOP), the launch site closest to Olathe. The data comes from the Iowa Environmental Mesonet.
- **HRRR model sounding** at Olathe *and* at the KTOP launch site. Saving both lets you compare model vs. observed at the same spot.
- **HRRR surface fields** at Olathe: 2 m temp/dew point/RH, 10 m wind, gusts, MSLP, precip type (rain/snow/freezing rain/sleet), precip rate, QPF, cloud cover, precipitable water, CAPE/CIN, reflectivity and visibility. It also works out theta-e and a feels-like temperature (wind chill or heat index).

The HRRR data is NOAA's free open data (AWS/Google/NOMADS), the same model Pivotal Weather plots.

## Setup

```bash
python -m venv venv
# Windows: venv\Scripts\activate    Mac/Linux: source venv/bin/activate
pip install -r requirements.txt
```
(If `cfgrib`/`eccodes` fail to install on Windows, use conda instead:
`conda install -c conda-forge herbie-data metpy`.)

## Run

```bash
python sounding_collector.py                          # latest 00Z/12Z
python sounding_collector.py --time 2026-12-15T12     # a specific time (UTC)
python sounding_collector.py --start 2026-12-01T00 --end 2026-12-15T12   # backfill
python sounding_collector.py --fxx 0 6 12 18          # also save HRRR forecasts valid at balloon time
python sounding_collector.py --station KSGF           # use Springfield instead of Topeka
```

Times are in UTC. In winter, 12Z = 6 AM and 00Z = 6 PM Central (7 AM / 7 PM in summer).

## Output (`data/` folder)

| File | What's in it |
|---|---|
| `soundings/KTOP_observed_YYYYMMDDHH.csv` | Every observed level: pressure, height, temp, dew point, RH, wind, mixing ratio, theta, theta-e |
| `soundings/HRRR_Olathe_YYYYMMDDHH_f00.csv` | HRRR sounding at Olathe (25 mb levels, underground levels removed) + omega |
| `soundings/HRRR_KTOP_YYYYMMDDHH_f00.csv` | HRRR sounding at the Topeka launch site |
| `surface_olathe.csv` | One row per time: all the HRRR surface fields |
| `sounding_summary.csv` | One row per sounding: LCL, CAPE/CIN, PW, freezing level, warm nose, 0-6 km shear, 850/700/500/250 mb temp, dew point, height and wind |

Running the same time again skips files that already exist (use `--force` to redo them). The summary files update in place without making duplicate rows.

## Run it automatically

Observed data usually posts 1-2 hours after the nominal time, so run at about **01:30Z and 13:30Z**.

- **Mac/Linux (cron, UTC machine):** `30 1,13 * * * cd /path/to/sounding_collector && venv/bin/python sounding_collector.py`
- **Windows Task Scheduler:** two daily triggers at 7:30 AM and 7:30 PM (8:30 during daylight time), action `venv\Scripts\python.exe sounding_collector.py`, "Start in" = this folder.

If the balloon data isn't posted yet, the HRRR part is still saved. The next run (or `--time ...`) fills in the observed sounding.

## Notes
- HRRR winds come relative to the model grid. The script rotates them to true north.
- f00 has no QPF (no time has passed in the model yet). Use `--fxx 6 12` etc. to get forecast QPF valid at that time.

## Running in the cloud (GitHub Actions)

Timberwolf Wx can run entirely on GitHub, so your PC can be off.

- `.github/workflows/timberwolf.yml` runs on GitHub's servers: 8:30 AM/PM CST (balloon + models),
  1:30 AM/PM CST (fresh models) and every hour at :05 (alerts, conditions, site). In summer (CDT) each
  run is an hour later on the clock.
- Collected data is kept on the repo's `data` branch (one fresh copy per run).
- The website is published by the workflow (Settings > Pages > Source: **GitHub Actions**).
- Your ntfy topic is the repository secret `NTFY_TOPIC`. Thresholds use the defaults in `alerts.py`.
- `python cloud_setup.py` (one time, on the PC) uploads the code and data and creates `.cloud_enabled`,
  which stops the PC from publishing or sending pushes. Delete `.cloud_enabled` to hand those back to the PC.
- Run a job by hand: repo > Actions > Timberwolf Wx > Run workflow.
