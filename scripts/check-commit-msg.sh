#!/usr/bin/env bash
# commit-msg hook: enforce plain Conventional Commits on the subject line.
set -euo pipefail
# Match bytes and ASCII ranges the same way whatever the caller's locale is.
export LC_ALL=C

msg_file="$1"
subject="$(head -n 1 "$msg_file")"

case "$subject" in
  "Merge branch '"*|"Merge branches '"*|"Merge pull request #"*) exit 0 ;;
  "Merge remote-tracking branch '"*|"Merge remote-tracking branches '"*) exit 0 ;;
  "Merge tag '"*|"Merge tags '"*|"Merge commit '"*|"Merge commits '"*) exit 0 ;;
  fixup!\ *|squash!\ *|amend!\ *) exit 0 ;;
esac

if [[ "$subject" =~ ^Revert\ \".+\"$ ]]; then
  exit 0
fi

pattern='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([A-Za-z0-9./_,-]+\))?!?: [^[:space:]]'
# UTF-8 bytes of the emoji planes (F0 9F), U+2600 to U+27BF, the star and
# circle at U+2B50 and U+2B55, and the emoji variation selector. Matched on a
# hex dump so it doesn't depend on the locale or the regex library.
hex=" $(printf '%s' "$subject" | od -An -v -tx1 | tr -s ' \n' '  ') "
emoji_bytes=' (f0 9f|e2 9[89a-e]|e2 ad 9[05]|ef b8 8f) '
shortcode='(^|[[:space:]]):[a-z0-9_+-]+:([[:space:]]|$)'
emoji=""
if [[ "$hex" =~ $emoji_bytes || "$subject" =~ $shortcode ]]; then
  emoji=yes
fi

if [[ -n "$emoji" ]] || ! [[ "$subject" =~ $pattern ]]; then
  {
    if [[ -n "$emoji" ]]; then
      echo "emoji aren't allowed in a commit subject, including :shortcode: words"
    fi
    echo "commit subject must be plain Conventional Commits:"
    echo "  <type>(<optional scope>): <description>"
    echo "  for example: fix: handle empty input, or fix(parser): handle empty input"
    echo "allowed types: feat fix docs style refactor perf test build ci chore revert"
    echo "got: $subject"
  } >&2
  exit 1
fi
