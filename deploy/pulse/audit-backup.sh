#!/usr/bin/env bash
# Encrypted copy of the audit database on a second machine (CERT-In 180-day logs, I-11).
#
#   audit-backup.sh run                     dump, encrypt, copy to the second machine, check it there
#   audit-backup.sh status                  age and size of the last good copy
#   audit-backup.sh restore FILE KEY DB     decrypt FILE into the new database DB and check its chain
#
# The dump is encrypted as it is read: clear text never touches a disk. This machine holds only the
# public certificate, so it cannot read its own backups; the private key stays with the key holder.
# Nothing here deletes a copy: the second machine does that (see README.md, "Audit backup").
#
# Settings: ~/.config/utinix/audit-backup.env (KEY=VALUE, no secrets):
#   UTINIX_AUDIT_BACKUP_TARGET=user@host:/absolute/folder
#   UTINIX_AUDIT_BACKUP_CERT=/path/to/audit-backup.crt
set -euo pipefail
umask 077

fail() { echo "audit-backup: $*" >&2; exit 1; }

SETTINGS="${UTINIX_AUDIT_BACKUP_ENV:-$HOME/.config/utinix/audit-backup.env}"
STATE="${UTINIX_STATE_DIR:-$HOME/.local/state/utinix/pulse}"
METRICS="$STATE/textfile/utinix_audit_backup.prom"
CONTAINER="${UTINIX_AUDIT_DB_CONTAINER:-utinix-dev-db}"
DB_USER="${UTINIX_AUDIT_DB_USER:-postgres}"
DB="${UTINIX_AUDIT_DB:-utinix_audit}"

# Read, never sourced: a settings file must not be able to run a command.
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -1 | tr -d '\r'; }
sql() { docker exec -i "$CONTAINER" psql -XAtq -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$1"; }
# The remote side never sees a prompt: an unknown host key or a missing login is an error.
remote() { ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 "$HOST" "$@"; }

run() {
  [[ -f "$SETTINGS" ]] || fail "no $SETTINGS: see deploy/pulse/README.md#audit-backup"
  local target cert dir name work size sum
  target="$(setting UTINIX_AUDIT_BACKUP_TARGET)"; cert="$(setting UTINIX_AUDIT_BACKUP_CERT)"
  [[ "$target" =~ ^([A-Za-z0-9_][A-Za-z0-9_.@-]*):(/[A-Za-z0-9_./-]+)$ ]] \
    || fail "UTINIX_AUDIT_BACKUP_TARGET must be user@host:/absolute/folder"
  HOST="${BASH_REMATCH[1]}"; dir="${BASH_REMATCH[2]%/}"
  [[ -f "$cert" ]] || fail "UTINIX_AUDIT_BACKUP_CERT: no such file"
  mkdir -p "$STATE/textfile"; chmod 755 "$STATE/textfile"
  exec 9>"$STATE/audit-backup.lock"
  flock -n 9 || fail "another run is still going"
  work="$(mktemp -d "$STATE/audit-backup.XXXXXX")"
  # shellcheck disable=SC2064  # expanded now on purpose: $work is local to run
  trap "rm -rf '$work'" EXIT
  name="utinix-audit-$(date -u +%Y%m%dT%H%M%SZ)"

  # Taken before the dump, so every chain in the dump reaches at least this row.
  sql "$DB" > "$work/$name.heads" \
    <<<"SELECT org_id || ' ' || seq || ' ' || hash FROM audit.chain_head ORDER BY org_id"
  docker exec "$CONTAINER" pg_dump -U "$DB_USER" -d "$DB" -Fc \
    | openssl cms -encrypt -binary -stream -aes-256-gcm -outform DER -out "$work/$name.cms" "$cert"
  ( cd "$work" && sha256sum "$name.cms" "$name.heads" > "$name.sha256" )

  # Names under .part until the checksums match there, so a half copy never looks like a backup.
  tar -C "$work" -cf - "$name.cms" "$name.heads" "$name.sha256" \
    | remote "umask 077 && mkdir -p '$dir/$name.part' && tar -C '$dir/$name.part' -xf -"
  sum="cd '$dir/$name.part' && sha256sum -c --quiet '$name.sha256' && sync"
  remote "$sum && mv '$dir/$name.part' '$dir/$name'" </dev/null \
    || fail "the copy on $HOST does not match"

  size="$(wc -c < "$work/$name.cms" | tr -d ' ')"
  {
    echo "# HELP utinix_audit_backup_last_success_timestamp_seconds Last audit copy checked on the second machine."
    echo "# TYPE utinix_audit_backup_last_success_timestamp_seconds gauge"
    echo "utinix_audit_backup_last_success_timestamp_seconds $(date +%s)"
    echo "# HELP utinix_audit_backup_size_bytes Size of the last encrypted audit copy."
    echo "# TYPE utinix_audit_backup_size_bytes gauge"
    echo "utinix_audit_backup_size_bytes $size"
  } > "$METRICS.tmp"
  chmod 644 "$METRICS.tmp"; mv "$METRICS.tmp" "$METRICS"
  echo "audit backup: $name ($size bytes) checked on $HOST"
}

status() {
  [[ -f "$METRICS" ]] || fail "no audit backup has succeeded on this machine"
  local at size
  at="$(sed -n 's/^utinix_audit_backup_last_success_timestamp_seconds //p' "$METRICS")"
  size="$(sed -n 's/^utinix_audit_backup_size_bytes //p' "$METRICS")"
  echo "last audit backup: $(( ($(date +%s) - at) / 60 )) minutes ago, $size bytes"
}

restore() {
  local file="${1:-}" key="${2:-}" db="${3:-}" base org seq hash bad ok
  [[ -f "$file" && -f "$key" && -n "$db" ]] || fail "usage: audit-backup.sh restore FILE.cms KEY NEW_DB"
  [[ "$db" =~ ^[a-z][a-z0-9_]{0,62}$ ]] || fail "NEW_DB: lower-case letters, digits and _ only"
  base="$(basename "$file" .cms)"
  ( cd "$(dirname "$file")" && sha256sum -c --quiet "$base.sha256" ) || fail "checksum does not match"
  # CREATE DATABASE fails if it exists, so a restore can never overwrite the live audit trail.
  sql postgres <<<"CREATE DATABASE $db" || fail "database $db was not created"
  if ! openssl cms -decrypt -binary -inform DER -in "$file" -inkey "$key" \
      | docker exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$db" --exit-on-error; then
    sql postgres <<<"DROP DATABASE $db"
    fail "restore failed; $db was dropped"
  fi
  while read -r org seq hash; do
    [[ "$org" =~ ^[0-9a-f-]{36}$ && "$seq" =~ ^[0-9]+$ && "$hash" =~ ^[0-9a-f]{64}$ ]] \
      || fail "$base.heads is not a list of chain heads"
    bad="$(sql "$db" <<<"SET app.org_id = '$org'; SELECT audit.verify_chain('$org')")"
    [[ -z "$bad" ]] || fail "$db: chain of $org is broken at row $bad"
    ok="$(sql "$db" <<<"SELECT EXISTS (SELECT 1 FROM audit.audit_event WHERE org_id = '$org'
      AND seq = $seq AND hash = '$hash') OR EXISTS (SELECT 1 FROM audit.chain_anchor
      WHERE org_id = '$org' AND seq >= $seq) OR $seq = 0")"
    [[ "$ok" == t ]] || fail "$db: row $seq of $org is missing or different"
    echo "chain ok: $org, $seq rows or more"
  done < "$(dirname "$file")/$base.heads"
  echo "restored into $db; the live database was not touched"
}

case "${1:-}" in
  run) run ;;
  status) status ;;
  restore) shift; restore "$@" ;;
  *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
