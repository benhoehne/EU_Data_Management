#!/usr/bin/env bash
# Weekly operator run for portal-sync (macOS / Linux). Guide: docs/weekly-operator.md
#
#   sync/scripts/weekly.sh [--pull] [--yes] [--no-fetch] [--config <file>]
#
#   --pull        git pull --ff-only first (refused if tracked files have local changes)
#   --yes         apply a pending database update without asking (never silent otherwise)
#   --no-fetch    run `cycle` (ingest + publish) instead of `cycle --fetch --auto`
#   --config F    use this config file (default: sync/runtime/config.toml, else sync/config.toml)
#
# Environment (rarely needed): PORTAL_SYNC_BIN (default <repo>/.venv/bin/portal-sync),
# WEEKLY_RUNTIME_DIR (default <repo>/sync/runtime; where backups and reports of THIS script go).
#
# Exit codes: the exit code of the portal-sync step that failed (see the exit-code table in
# docs/operator-runbook.md), or 64 wrong usage, 65 local problem (no venv, no config, local git
# changes, git pull or backup failed), 66 you answered "no" to the database update.

set -euo pipefail

main() {
  local here root sync_dir ps_bin config runtime reports backups stamp log
  local do_pull=0 assume_yes=0 do_fetch=1

  while [ $# -gt 0 ]; do
    case "$1" in
      --pull) do_pull=1 ;;
      --yes|-y) assume_yes=1 ;;
      --no-fetch) do_fetch=0 ;;
      --config|-c)
        if [ $# -lt 2 ]; then echo "error: --config needs a file" >&2; return 64; fi
        config="$2"; shift ;;
      -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]:-$0}" | sed 's/^# \{0,1\}//'; return 0 ;;
      *) echo "error: unknown option: $1 (try --help)" >&2; return 64 ;;
    esac
    shift
  done

  here="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
  sync_dir="$(cd "$here/.." && pwd)"
  root="$(cd "$sync_dir/.." && pwd)"
  ps_bin="${PORTAL_SYNC_BIN:-$root/.venv/bin/portal-sync}"
  runtime="${WEEKLY_RUNTIME_DIR:-$sync_dir/runtime}"
  reports="$runtime/reports"
  backups="$runtime/backup"

  if [ -z "${config:-}" ]; then
    if [ -f "$sync_dir/runtime/config.toml" ]; then config="$sync_dir/runtime/config.toml"
    elif [ -f "$sync_dir/config.toml" ]; then config="$sync_dir/config.toml"
    else
      echo "error: no config found (looked for sync/runtime/config.toml and sync/config.toml)." >&2
      return 65
    fi
  fi
  if [ ! -f "$config" ]; then echo "error: config file not found: $config" >&2; return 65; fi
  config="$(cd "$(dirname "$config")" && pwd)/$(basename "$config")"
  if [ ! -x "$ps_bin" ]; then
    echo "error: $ps_bin not found. Set up the environment first (docs/operator-runbook.md, one-time setup)." >&2
    return 65
  fi

  mkdir -p "$reports" "$backups"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  log="$reports/weekly-$stamp.log"
  : > "$log"
  # Everything printed from here on also goes to the log. Unbuffered so that prompts
  # (e.g. "press Enter after the EU Login") appear at once.
  export PYTHONUNBUFFERED=1
  exec > >(tee -a "$log") 2>&1

  echo "== weekly run $stamp =="
  echo "config: $config"
  echo "log:    $log"
  cd "$sync_dir"

  local tmp rc
  tmp="$(mktemp)"
  # shellcheck disable=SC2064
  trap "rm -f '$tmp'" EXIT

  # run <cmd...>: run it, copy its output to $tmp, set rc without tripping `set -e`.
  run() {
    set +e
    "$@" 2>&1 | tee "$tmp"
    rc=${PIPESTATUS[0]:-${pipestatus[1]:-0}}
    set -e
  }
  psync() { run "$ps_bin" "$@" --config "$config"; }

  explain() { # explain <code>: one line, meaning from the runbook exit-code table
    case "$1" in
      2) echo "configuration problem (no/invalid config, missing master or key, schema behind or newer than the code)" ;;
      3) echo "nothing to report / decision refused (see the message above)" ;;
      10) echo "portal login required: the EU Login did not complete" ;;
      11) echo "portal access denied for this account" ;;
      20|21|22|23) echo "portal export problem (20 schema changed, 21 incomplete, 22 unavailable, 23 validation failed)" ;;
      30) echo "shared folder problem: not reachable or not synced yet; wait for OneDrive, then run again" ;;
      31) echo "a publish guard failed; nothing was published (see the guard lines above)" ;;
      32) echo "publish failed after writing (checksum mismatch); the old manifest is untouched" ;;
      33) echo "another run is active (cycle lock); finish or close it, then run again" ;;
      34) echo "recovery refused or failed" ;;
      35) echo "stale master: the shared folder is AHEAD of this machine's master; do not run a cycle here, see docs/weekly-operator.md" ;;
      36) echo "this master was HANDED OVER to another machine; run the weekly script on that machine" ;;
      *) echo "unexpected error (see the message above)" ;;
    esac
  }
  fail() { # fail <step> <code>
    echo
    echo "STOPPED at step $1: exit code $2 - $(explain "$2")"
    echo "Log: $log"
    return "$2"
  }
  note_fetch_published() {
    case "$1" in
      10|11|20|21|22|23)
        echo "Note: the portal fetch failed, but edits from the inbox were still ingested and published (the run continues without new portal data)." ;;
    esac
  }

  # ---- a. optional git pull
  if [ "$do_pull" -eq 1 ]; then
    echo; echo "== a. git pull --ff-only =="
    if [ -n "$(git -C "$root" status --porcelain --untracked-files=no)" ]; then
      echo "STOPPED at step a: tracked files have local changes; not pulling. Ask the developer, or undo your changes (git status)."
      return 65
    fi
    before="$(git -C "$root" rev-parse HEAD)"
    if ! git -C "$root" pull --ff-only; then
      echo "STOPPED at step a: git pull --ff-only failed (no network, or the local branch has diverged)."
      return 65
    fi
    after="$(git -C "$root" rev-parse HEAD)"
    if [ "$before" != "$after" ]; then
      echo "Updated from ${before:0:8} to ${after:0:8}. If the release notes mention new software dependencies, update the environment first."
    else
      echo "Already up to date."
    fi
  fi

  # ---- b. doctor, schema
  echo; echo "== b. doctor =="
  psync doctor
  if [ "$rc" -ne 0 ]; then
    if grep -q "schema is behind" "$tmp"; then
      cur="$(sed -n 's/.*(at \(.*\), code head .*/\1/p' "$tmp" | head -1)"
      head_rev="$(sed -n 's/.*code head \([^)]*\)).*/\1/p' "$tmp" | head -1)"
      # Is this master handed over? (guard 36 runs before the schema check)
      psync conflicts list >/dev/null 2>&1 || true
      if [ "$rc" -eq 36 ]; then fail b 36; return $?; fi
      echo
      echo "The database schema is behind this software: ${cur:-unknown} -> ${head_rev:-unknown}."
      if [ "$assume_yes" -eq 1 ]; then
        echo "--yes given: applying the database update."
      else
        printf 'Apply database update now? [y/N] '
        ans=""
        read -r ans || ans=""
        echo "$ans" >> "$log"
        case "$ans" in
          y|Y|yes|YES|Yes) ;;
          *) echo "STOPPED: database update not applied (nothing changed)."; return 66 ;;
        esac
      fi
      # `db upgrade` makes no backup itself: copy first (online backup, consistent).
      backup_file="$backups/pre-upgrade-$stamp.sqlite3"
      run "$ps_bin" db backup "$backup_file" --config "$config"
      if [ "$rc" -ne 0 ]; then
        echo "STOPPED: could not back up the database before the update (exit $rc); not upgrading."
        return 65
      fi
      psync db upgrade
      if [ "$rc" -ne 0 ]; then fail "b (db upgrade; backup is $backup_file)" "$rc"; return $?; fi
      psync doctor
      if [ "$rc" -ne 0 ]; then fail "b (doctor after upgrade)" "$rc"; return $?; fi
      echo "Database updated. If the release notes say so, also run: portal-sync db rebuild-partners"
    else
      fail b "$rc"; return $?
    fi
  fi

  # ---- c. status
  echo; echo "== c. status =="
  psync status
  if [ "$rc" -ne 0 ]; then fail c "$rc"; return $?; fi

  # ---- d. cycle
  echo
  if [ "$do_fetch" -eq 1 ]; then
    echo "== d. cycle --fetch --auto (a browser opens: log in to EU Login, then press Enter here) =="
    psync cycle --fetch --auto
  else
    echo "== d. cycle (no portal fetch) =="
    psync cycle
  fi
  cycle_rc=$rc
  cycle_out="$(cat "$tmp")"
  if [ "$cycle_rc" -ne 0 ]; then note_fetch_published "$cycle_rc"; fail d "$cycle_rc"; return $?; fi

  # ---- e. held conflicts
  echo; echo "== e. held conflicts =="
  psync conflicts list
  if [ "$rc" -ne 0 ]; then fail e "$rc"; return $?; fi
  held="$(sed -n 's/^\([0-9][0-9]*\) held operation(s) open.*/\1/p' "$tmp" | tail -1)"
  held="${held:-0}"
  if [ "$held" -gt 0 ]; then
    echo
    echo ">>> $held held conflict(s) wait for YOUR decision. Resolve each one, for example:"
    echo "    portal-sync conflicts resolve <id> --keep held      (apply the held value)"
    echo "    portal-sync conflicts resolve <id> --keep current   (keep the master value)"
    echo "    then run this script again (or 'portal-sync cycle') to publish the decisions."
  fi

  # ---- f. identity report
  echo; echo "== f. identity-report =="
  psync identity-report
  if [ "$rc" -eq 0 ]; then
    { echo "=== $stamp ==="; cat "$tmp"; echo; } >> "$reports/identity-report-$(date -u +%Y-%m-%d).txt"
    echo "(appended to $reports/identity-report-$(date -u +%Y-%m-%d).txt)"
  elif [ "$rc" -eq 3 ]; then
    echo "Note: no retained raw exports yet, so there is no identity report this week (not an error)."
  else
    fail f "$rc"; return $?
  fi

  # ---- g. summary
  echo; echo "== summary =="
  printf '%s\n' "$cycle_out" | grep -E '^ +phase (1|7) ' | sed 's/^ */  /' || true
  echo "  held conflicts open: $held"
  echo "  log: $log"
  echo "Weekly run finished."
  return 0
}

# Everything is parsed before anything runs (safe if `git pull` replaces this file).
main "$@"
status=$?
# Close our output so the logging tee sees EOF and flushes the last lines into the log.
exec >&- 2>&-
sleep 0.3
exit "$status"
