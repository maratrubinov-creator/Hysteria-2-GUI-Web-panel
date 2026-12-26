#!/bin/bash
# usage: release.sh VERSION "тема RU / subject EN" "тело RU\nbody EN"
# Проверяет проект, коммитит изменения и пушит в main. Раздел «Releases» затем собирает workflow `releases`.
set -eu
cd "$(git rev-parse --show-toplevel)"
V="$1"
# Используем настройки текущего репозитория или стандартные переменные Git.
git -c user.useConfigOnly=true var GIT_AUTHOR_IDENT >/dev/null
git -c user.useConfigOnly=true var GIT_COMMITTER_IDENT >/dev/null
if [ -n "$(git ls-files --others --exclude-standard)" ]; then
  echo "есть файлы вне Git, добавьте их или удалите:"; git ls-files --others --exclude-standard; exit 1
fi
grep -q "^VERSION = \"$V\"$" server.py || { echo "server.py: VERSION должен быть $V"; exit 1; }
[ "$(grep -m1 '^## ' CHANGELOG.md)" = "## $V" ] || { echo "CHANGELOG.md: первым должен идти раздел ## $V"; exit 1; }
[ "$(grep -m1 '^## ' CHANGELOG.en.md)" = "## $V" ] || { echo "CHANGELOG.en.md: первым должен идти раздел ## $V"; exit 1; }
python3 -m py_compile server.py tools/releases.py
tmp_js=$(mktemp --suffix=.js)
trap 'rm -f "$tmp_js"' EXIT
python3 - "$tmp_js" <<'PY'
import re, sys
js = re.search(r'<script>(.*)</script>', open('index.html', encoding='utf-8').read(), re.S).group(1)
open(sys.argv[1], 'w', encoding='utf-8').write(js)
PY
node --check "$tmp_js" || { echo "index.html: ошибка в JS"; exit 1; }
python3 -m unittest discover -s tests
find . -name __pycache__ -prune -exec rm -rf {} +
git add -u
git commit -qm "$2" -m "$(printf '%b' "$3")"
git push -q origin HEAD:main && git log --oneline -2
