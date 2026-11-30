#!/usr/bin/env bash
# /cleartmp helper: list and permanently clear the contents of the OpenCode
# scratch directory. Only /tmp/opencode (or the case variant /tmp/OpenCode on
# case-insensitive filesystems) is allowed. The directory itself is kept; the
# skill never passes a path and never falls back to a raw rm.
set -euo pipefail

refuse() {
  printf 'REFUSED %s\n' "$1" >&2
  exit 3
}

root=''
for candidate in /tmp/opencode /tmp/OpenCode; do
  [ -e "$candidate" ] || continue
  [ ! -L "$candidate" ] || refuse 'SYMLINK_ROOT'
  if [ -d "$candidate" ]; then
    root="$(cd "$candidate" && pwd -P)"
    break
  fi
done
[ -n "$root" ] || {
  printf 'REFUSED TMP_ROOT_NOT_FOUND\n' >&2
  exit 2
}
name="$(basename "$root")"
case "$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')" in
  opencode) ;;
  *) refuse 'OUTSIDE_ALLOWED_ROOT' ;;
esac

count_items() {
  find "$root" -mindepth 1 -maxdepth 1 -print 2>/dev/null | wc -l | tr -d '[:space:]'
}

case "${1:-}" in
  list)
    printf 'TMP_ROOT %s\n' "$root"
    printf 'TMP_TOTAL %s\n' "$(du -sh "$root" 2>/dev/null | cut -f1)"
    printf 'TMP_ITEMS %s\n' "$(count_items)"
    find "$root" -mindepth 1 -maxdepth 1 -print0 2>/dev/null | while IFS= read -r -d '' item; do
      kb="$(du -sk "$item" 2>/dev/null | cut -f1)"
      human="$(du -sh "$item" 2>/dev/null | cut -f1)"
      printf '%s\t%s\t%s\n' "$kb" "$human" "$(basename "$item")"
    done | sort -nr
    ;;

  delete)
    shift
    confirm=''
    while [ "$#" -gt 0 ]; do
      case "$1" in
        --confirm)
          confirm="${2:-}"
          shift 2
          ;;
        *) refuse 'UNKNOWN_ARGUMENT' ;;
      esac
    done
    [ "$confirm" = 'CLEAR' ] || refuse 'CONFIRMATION_MISMATCH'
    total="$(count_items)"
    [ "$total" -gt 0 ] || {
      printf 'COMPLETE nothing to delete\n'
      exit 0
    }
    find "$root" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
    remaining="$(count_items)"
    [ "$remaining" -eq 0 ] || refuse 'DELETE_INCOMPLETE'
    printf 'DELETED %s items\n' "$total"
    ;;

  --help|-h|'')
    printf 'Usage: cleartmp.sh list\n'
    printf '       cleartmp.sh delete --confirm CLEAR\n'
    ;;

  *)
    refuse 'UNKNOWN_COMMAND'
    ;;
esac
