#!/bin/bash
# 介面自檢的三種寬度同時跑，參數照給 check_pages.py；只印沒過的與最後一行，任何一種沒過就算沒過。
cd "$(dirname "$0")/.." || exit 1
# 中文、英文、假的語言用比較寬的字型（DejaVu，比使用者電腦上的都寬）；本來就最長的那幾種用平常寬的（Inter）
case " $* " in *" fr "*|*" ja "*|*" widest "*) font=usual;; *) font=wide;; esac
export FONTCONFIG_FILE="${FONTCONFIG_FILE:-$PWD/tests/$font.conf}"
fc-match "$([ $font = usual ] && echo Inter || echo 'DejaVu Sans')" | grep -qiE "inter|dejavu" || { echo "這台電腦沒有要用的字型（$font）"; exit 1; }
out=$(mktemp -d); jobs=()
for size in 電腦 平板 手機; do SEEN="$out" SIZE=$size python3 -u tests/check_pages.py "$@" > "$out/$size.txt" 2>&1 & jobs+=($!); done
bad=0
for job in "${jobs[@]}"; do wait "$job" || bad=1; done
for size in 電腦 平板 手機; do echo "== $size"; grep -v "^ok" "$out/$size.txt"; done
# 只看平常那一套：別的語言的名稱不一樣，要另外寫一份理由
case " $* " in *" --lang "*) ;; *) [ -n "$ONLY" ] || { echo "== 沒量過的"; python3 tests/check_pages.py --unseen "$out" | grep -v "^ok"; [ "${PIPESTATUS[0]}" = 0 ] || bad=1; };; esac
exit $bad
