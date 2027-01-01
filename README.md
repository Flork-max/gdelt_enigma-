# gdelt_enigma-
Fetchs gdelt event data and cleans it via LLM

# GDELT cleaner

The cleaner uses GDELT URLs to find candidate articles about political violence or armed conflict in Pakistan. It excludes routine crime and unrelated news. For an article with a supported location and one gazetteer match, it replaces the location and coordinates and preserves the originals. The GDELT date and event code remain source metadata. A corrected row is still an article-derived report.

## Run on Windows

Unzip the package into your cleaner folder or copy your existing `events.json` and `gazetteer.csv` beside the script. Use Python 3.11 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:GROQ_API_KEY = Read-Host "Groq API key"
$env:OPENROUTER_API_KEY = Read-Host "OpenRouter API key"
$env:MODEL_CHAIN = "groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-20b,openrouter:openrouter/free"
.\.venv\Scripts\python.exe clean_gdelt.py events.json --gazetteer gazetteer.csv --limit 15
```

Supply a key for at least one configured provider. For Gemini add `,gemini:gemini-3.1-flash-lite` to the chain and set `GEMINI_API_KEY`. For paid DeepSeek add `,deepseek:deepseek-flash` and set `DEEPSEEK_API_KEY`. Provider availability and free quotas depend on your account. Keep API keys in your environment or scheduler secrets.

The gazetteer (`gazetteer.csv.gz`, about 143,000 rows) lists Pakistani districts, tehsils, towns and villages with their province, district and tehsil. It is built by `tools/build_gazetteer.py` from GeoNames and geoBoundaries (see "Rebuild the gazetteer" below). The CSV needs `name,latitude,longitude`; `province,district,tehsil,location_type,population` and a pipe separated `aliases` column are used when present. A `.gz` file is read directly.

How a place is matched (`gazetteer_match.py`): the text is split into parts ("Reko Diq, Chagai district, Balochistan"), province names are spotted, and each part is looked up (exact after cleaning, then a careful spelling match). A named district narrows the other parts. A district name beats a city, a city beats a tehsil, a tehsil beats a village. If every remaining candidate sits in one district, that district is the answer. The same village name in different districts stays `ambiguous` unless one is clearly much bigger. Results carry `district`, `province`, `tehsil`, `match_level` and `match_method`. GDELT's own coordinates are never used to pick a district, because they were wrong in many rows.

The script retries transient provider errors once with a short delay. It switches models after persistent provider errors, rate limits, or invalid responses. It records the provider and returned model ID for usable responses. Exhausting the model chain produces a review row with `model_error`.

## Save in Supabase

Run `supabase.sql` in your project's SQL Editor. It creates the table `gdelt_cleaner_results`. Configure the project URL and a server-side secret key.

```powershell
$env:SUPABASE_URL = "https://YOUR-PROJECT.supabase.co"
$env:SUPABASE_KEY = Read-Host "Supabase server-side secret key"
.\.venv\Scripts\python.exe clean_gdelt.py events.json --gazetteer gazetteer.csv --limit 15 --save-supabase
```

Filter the table by `review_status = 'kept'` for cleaned rows. Other rows carry their status and details in `payload`. Writes upsert by GDELT event ID. Runs skip earlier kept and discarded records and respect retry timestamps for pending rows. Model failures are eligible again after 15 minutes. Other review or access failures are eligible after six hours. A write error leaves the CSV row available for inspection and sets the program exit code to 1.

A new event for an article that is already saved reuses that result, with no download or model call. A page that cannot be fetched, or a row that needs review, is tried at most 5 times. Model errors are not counted. `--ignore-retry-wait` tries such rows again. `slim_old_rows.sql` sets up a daily job that strips `inaccessible` and `discarded` rows older than 5 days down to the fields needed to avoid repeat work.

## Fetch new rows automatically

Authenticate the account running the script with BigQuery Application Default Credentials. For a local trial with the Google Cloud CLI, run `gcloud auth application-default login`. Use a Google Cloud project allowed to run BigQuery jobs. For an unattended runner, configure its service identity or workload identity.

```powershell
.\.venv\Scripts\python.exe clean_gdelt.py --bigquery-project YOUR-GCP-PROJECT --gazetteer gazetteer.csv --limit 50 --lookback-days 3 --save-supabase
```

Schedule that command in Windows Task Scheduler or your existing runner. Set the working directory to the project folder and make the credentials available to the account that runs the job. Run one instance at a time. The BigQuery command reads UTC partitions for Pakistan with root codes 18 to 20, then takes up to the configured number of eligible rows. It caps each query at 2 GB by default. `--max-bytes-billed` sets the cap in bytes.

The rolling window includes today. Rows older than the window can be retried by widening `--lookback-days` or rerunning their JSON export. Check whether the number processed per day keeps up with incoming rows before relying on a schedule. Free-tier endpoints can exhaust their quotas. CSVs reflect the latest run with eligible rows and are overwritten on the next such run.


## Modes and schedule

| Mode | What it does | BigQuery | Workflow |
|---|---|---|---|
| `live` | Newest events of the last 2 days, newest first, up to `--max-articles` articles. | about 70 MB per run | `gdelt-cleaner.yml`, every 30 minutes |
| `backfill` | Older days from `--start-date`, oldest first, 10 days per query, resumes after the newest finished backfill day. | about 340 MB per run | `gdelt-backfill.yml`, every 3 hours |
| `retry` | Rows saved earlier as inaccessible, model_error, review_location or review_relevance, read back from Supabase. | none | `gdelt-retry.yml`, every 6 hours or by hand |

`--max-articles` counts different articles, not event rows. One article often has ten GDELT rows and the LLM is called once per article, so this is the number that uses quota. `--limit` still works when `--max-articles` is not given.

Before the LLM, `prefilter.py` drops articles with no violence words at all (status `discarded`, reason `prefilter_no_conflict_terms`, no LLM call). Use `--no-prefilter` to switch it off.

A run stops early after 8 model failures in a row (`--max-model-errors-in-a-row`) so an exhausted free quota does not waste the whole run. The end of each run prints the provider's `x-ratelimit-*` headers, which show the real daily request limit of the Groq account.

After the gazetteer changes, run `gdelt-retry.yml` by hand once with `ignore_wait` ticked. Old rows that stopped at `place_not_in_gazetteer` are tried again with the new gazetteer.

## Rebuild the gazetteer

```
python tools/build_gazetteer.py \
  --geonames PK.txt \
  --adm2 PAK-ADM2.geojson --adm3 PAK-ADM3.geojson \
  --curated gazetteer_curated.csv \
  --out gazetteer.csv && gzip -9 gazetteer.csv
```

`PK.txt` is the GeoNames Pakistan dump. The two GeoJSON files are geoBoundaries ADM2 and ADM3 for Pakistan. Known limits: the boundaries are older than the newest district splits, so a place in a new district is filed under its old parent unless GeoNames lists the new district itself; Azad Kashmir and Gilgit-Baltistan districts are coarse in the boundary data; alternate names are not hand checked. Add hand checked places to `gazetteer_curated.csv`.

## Tests

`python -m unittest -q` runs the matcher, prefilter, mode and pipeline tests. No network or API key is needed.
