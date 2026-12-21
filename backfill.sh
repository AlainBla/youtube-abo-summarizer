#!/usr/bin/env bash
# Nightly retry of missing transcripts: every video published within the last
# BACKFILL_DAYS (default 7) that has no transcript yet gets one more caption
# fetch and, when that works, its summary. Captions often appear hours or days
# after the release, and the hourly collect run only looks back four hours.
#
# Runs repair.py --days, so country_blocked videos are never retried and
# whisper_failed ones keep their marker. BACKFILL_EXCLUDE_CHANNELS (cron.env,
# comma-separated channel IDs) leaves channels out entirely. On exit 10 (a
# summary written) the archive is re-exported exactly as collect.sh does it.
#
# Schedule once a night, e.g.  17 3 * * *  /path/to/backfill.sh
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"

# Host-specific settings live in cron.env, which is gitignored -- this
# repository is public. See cron.env.example.
if [ -f "$REPO/cron.env" ]; then
    # shellcheck source=/dev/null
    . "$REPO/cron.env"
fi

EXPORT_OUTPUT="${EXPORT_OUTPUT:-$REPO/yt.html}"
SYNC_URL="${SYNC_URL:-}"
EXPORT_USER="${EXPORT_USER:-}"
EXPORT_READ_DAYS="${EXPORT_READ_DAYS:-}"
BACKFILL_DAYS="${BACKFILL_DAYS:-7}"
BACKFILL_EXCLUDE_CHANNELS="${BACKFILL_EXCLUDE_CHANNELS:-}"
BACKFILL_TIMEOUT="${BACKFILL_TIMEOUT:-60m}"
EXIT_NEW_VIDEOS=10
LOG="$REPO/backfill.log"

cd "$REPO"
source .venv/bin/activate

echo "[$(date -Iseconds)] backfill: last $BACKFILL_DAYS days${BACKFILL_EXCLUDE_CHANNELS:+, without $BACKFILL_EXCLUDE_CHANNELS}" >> "$LOG"

exclude_args=()
if [ -n "$BACKFILL_EXCLUDE_CHANNELS" ]; then
    exclude_args=(--exclude-channel "$BACKFILL_EXCLUDE_CHANNELS")
fi

rc=0
timeout -k 30s "$BACKFILL_TIMEOUT" python3 repair.py --days "$BACKFILL_DAYS" \
    ${exclude_args[@]+"${exclude_args[@]}"} >> "$LOG" 2>&1 || rc=$?

if [ "$rc" -eq "$EXIT_NEW_VIDEOS" ]; then
    sync_args=()
    if [ -n "$SYNC_URL" ]; then
        sync_args=(--sync-url "$SYNC_URL")
    fi
    if [ -z "$SYNC_URL" ]; then
        # Losing this is silent and total: the export drops the whole sync UI.
        echo "[$(date -Iseconds)] WARNING: SYNC_URL is unset -- exporting without sync support. Set it in cron.env." >> "$LOG"
    fi

    user_args=()
    if [ -n "$EXPORT_USER" ]; then
        user_args=(--user "$EXPORT_USER")
        if [ -n "$EXPORT_READ_DAYS" ]; then
            user_args+=(--read-days "$EXPORT_READ_DAYS")
        fi
    fi

    python3 export.py --all ${sync_args[@]+"${sync_args[@]}"} ${user_args[@]+"${user_args[@]}"} --output "$EXPORT_OUTPUT" >> "$LOG" 2>&1
elif [ "$rc" -ne 0 ]; then
    echo "[$(date -Iseconds)] ERROR: repair.py exited $rc." >> "$LOG"
    exit "$rc"
fi
