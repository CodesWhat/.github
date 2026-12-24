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
  "Merge tag '"*|"Merge tags '"*|"Merge commit '"*|"Merge commits '"*|"Merge https://"*) exit 0 ;;
  fixup!\ *|squash!\ *|amend!\ *) exit 0 ;;
esac

if [[ "$subject" =~ ^Revert\ \".+\"$ ]]; then
  exit 0
fi

pattern='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([A-Za-z0-9./_,-]+\))?!?: [^[:space:]]'
# UTF-8 bytes of the characters that show as emoji, matched on a hex dump so
# it doesn't depend on the locale or the regex library. That's the emoji planes
# (F0 9F), the variation selector U+FE0F that turns a text symbol into emoji
# (EF B8 8F), and the characters below U+FFFF with the Unicode
# Emoji_Presentation property. Other symbols, such as U+2610 and U+2713, are
# text and stay allowed.
hex=" $(printf '%s' "$subject" | od -An -v -tx1 | tr -s ' \n' '  ') "
emoji_bytes='f0 9f|ef b8 8f'
emoji_bytes+='|e2 8c 9[ab]'                           # U+231A-231B
emoji_bytes+='|e2 8f (a[9abc]|b0|b3)'                 # U+23E9-23EC 23F0 23F3
emoji_bytes+='|e2 97 b[de]'                           # U+25FD-25FE
emoji_bytes+='|e2 98 9[45]'                           # U+2614-2615
emoji_bytes+='|e2 99 (8[89a-f]|9[0-3]|bf)'            # U+2648-2653 267F
emoji_bytes+='|e2 9a (93|a[1ab]|b[de])'               # U+2693 26A1 26AA-26AB 26BD-26BE
emoji_bytes+='|e2 9b (8[45e]|94|aa|b[235ad])'         # U+26C4-26C5 26CE 26D4 26EA 26F2-26FD
emoji_bytes+='|e2 9c (85|8[ab]|a8)'                   # U+2705 270A-270B 2728
emoji_bytes+='|e2 9d (8[ce]|9[3457])'                 # U+274C 274E 2753-2755 2757
emoji_bytes+='|e2 9e (9[567]|b[0f])'                  # U+2795-2797 27B0 27BF
emoji_bytes+='|e2 ac 9[bc]'                           # U+2B1B-2B1C
emoji_bytes+='|e2 ad 9[05]'                           # U+2B50 2B55
emoji_bytes=" ($emoji_bytes) "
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
