#!/bin/bash
# usage: release.sh VERSION "тема RU / subject EN" "тело RU\nbody EN"
# Проверяет проект, коммитит изменения и пушит в main. Раздел «Releases» затем собирает workflow `releases`.
# SESSION_LINK (необязательно): ссылка сессии для подписи коммита. Новые файлы сначала добавить через git add.
set -eu
cd "$(git rev-parse --show-toplevel)"
V="$1"
if [ -n "$(git ls-files --others --exclude-standard)" ]; then
  echo "есть файлы вне Git, добавьте их или удалите:"; git ls-files --others --exclude-standard; exit 1
fi
grep -q "^VERSION = \"$V\"$" server.py || { echo "server.py: VERSION должен быть $V"; exit 1; }
[ "$(grep -m1 '^## ' CHANGELOG.md)" = "## $V" ] || { echo "CHANGELOG.md: первым должен идти раздел ## $V"; exit 1; }
[ "$(grep -m1 '^## ' CHANGELOG.en.md)" = "## $V" ] || { echo "CHANGELOG.en.md: первым должен идти раздел ## $V"; exit 1; }
python3 -m py_compile server.py tools/releases.py
python3 - <<'PY'
import re, subprocess, sys
js = re.search(r'<script>(.*)</script>', open('index.html', encoding='utf-8').read(), re.S).group(1)
open('/tmp/_hy2_app.js', 'w', encoding='utf-8').write(js)
if subprocess.call(['node', '--check', '/tmp/_hy2_app.js']) not in (0,):
    sys.exit('index.html: ошибка в JS')
PY
python3 -m unittest discover -s tests
find . -name __pycache__ -prune -exec rm -rf {} +
SIGN="Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
[ -n "${SESSION_LINK:-}" ] && SIGN="$SIGN
Claude-Session: $SESSION_LINK"
git add -u && git -c user.name=Claude -c user.email=noreply@anthropic.com commit -qm "$2

$(printf '%b' "$3")

$SIGN"
git push -q origin HEAD:main && git log --oneline -2
