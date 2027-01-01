#!/usr/bin/env bash
# Usage: run.sh rss|live|backfill|retry
set -euo pipefail
job="${1:?Usage: run.sh rss|live|backfill|retry}"
set -a; . "$HOME/pipeline.env"; set +a

if [ "$job" = rss ]; then
  cd "$HOME/rss-archiver-amna"
  exec flock -n /tmp/rss.lock timeout 12m .venv/bin/python collector.py
fi

cd "$HOME/gdelt-cleaner-amna"
common=(--gazetteer gazetteer.csv.gz --save-supabase)
bigquery=(--bigquery-project "$GCP_PROJECT_ID" --max-bytes-billed 2000000000)

# One cleaner job at a time, so they do not share the model quota or files.
# A live run is skipped if another job is busy; the others wait their turn.
case "$job" in
  live)
    exec flock -n /tmp/cleaner.lock timeout 25m .venv/bin/python clean_gdelt.py \
      --mode live "${bigquery[@]}" --lookback-days 2 --max-articles 60 "${common[@]}" ;;
  backfill)
    exec flock -w 1800 /tmp/cleaner.lock timeout 40m .venv/bin/python clean_gdelt.py \
      --mode backfill "${bigquery[@]}" --start-date "$BACKFILL_START" --chunk-days 10 \
      --resume-from-supabase --max-articles 100 "${common[@]}" ;;
  retry)
    exec flock -w 3000 /tmp/cleaner.lock timeout 30m .venv/bin/python clean_gdelt.py \
      --mode retry --max-articles 60 "${common[@]}" ;;
  *)
    echo "Unknown job: $job" >&2; exit 2 ;;
esac
