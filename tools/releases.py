#!/usr/bin/env python3
"""Publishes the changelog as GitHub releases: one per version, tagged vX.Y.

Run by .github/workflows/releases.yml on every change of the changelog on main.
Missing releases are created, changed notes are rewritten, nothing is deleted.
--dry-run only shows what would be done. Needs the whole history and gh.
"""
import hashlib, json, os, re, subprocess, sys, tempfile, time

HEAD = re.compile(r'^## ([0-9]+(?:\.[0-9]+)+)\s*$', re.M)
CHECKSUM_FILES = ('server.py', 'index.html', 'sync_tls.py', 'install.sh')


def build_checksums(sha):
    lines = []
    for name in CHECKSUM_FILES:
        exists = subprocess.run(['git', 'cat-file', '-e', f'{sha}:{name}'], capture_output=True).returncode == 0
        if not exists:
            continue
        raw = subprocess.run(['git', 'show', f'{sha}:{name}'], check=True, capture_output=True).stdout
        digest = hashlib.sha256(raw).hexdigest()
        lines.append(f'{digest}  {name}\n')
    return ''.join(lines)


def upload_checksums(tag, sha, dry=False):
    sums = build_checksums(sha)
    if not sums:
        return
    if dry:
        print('would upload SHA256SUMS for', tag)
        return
    fd, tmp_path = tempfile.mkstemp(prefix='hy2-sums-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(sums)
        run('gh', 'release', 'upload', tag, tmp_path + '#SHA256SUMS', '--clobber')
        print('uploaded SHA256SUMS', tag)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def run(*args, stdin=None):
    return subprocess.run(args, check=True, capture_output=True, text=True, encoding='utf-8', input=stdin).stdout


def order(v):
    return tuple(map(int, v.split('.')))


def sections(text):
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    parts = HEAD.split(text)[1:]
    return {v: body.strip() for v, body in zip(parts[::2], parts[1::2])}


def commits(wanted):
    """The last commit of main that carried each version at the top of the changelog."""
    found = {}
    for sha in run('git', 'log', '--first-parent', '--reverse', '--format=%H', 'HEAD').split():
        text = subprocess.run(['git', 'show', sha + ':CHANGELOG.md'], capture_output=True, text=True, encoding='utf-8').stdout
        top = HEAD.search(re.sub(r'<!--.*?-->', '', text, flags=re.S))
        if top and top[1] in wanted:
            found[top[1]] = sha
    return found


def main():
    dry = '--dry-run' in sys.argv
    ru = sections(open('CHANGELOG.md', encoding='utf-8').read())
    en = sections(open('CHANGELOG.en.md', encoding='utf-8').read())
    versions = sorted(ru, key=order)
    at = commits(set(versions))
    have = {}
    if not dry:
        for r in json.loads(run('gh', 'api', '--paginate', '--slurp', 'repos/{owner}/{repo}/releases')):
            for x in r:
                have[x['tag_name']] = x
    for v in versions:
        tag, notes = 'v' + v, ru[v]
        if v in en:
            notes += '\n\n---\n\n**English**\n\n' + en[v]
        latest = '--latest=' + ('true' if v == versions[-1] else 'false')
        if tag in have:
            if (have[tag]['body'] or '').replace('\r\n', '\n').strip() != notes.strip() and not dry:
                run('gh', 'release', 'edit', tag, '--notes-file', '-', stdin=notes)
                print('updated', tag)
            assets = {a.get('name') for a in have[tag].get('assets') or []}
            if order(v) >= (0, 8, 0) and 'SHA256SUMS' not in assets:
                sha = at.get(v)
                if sha:
                    upload_checksums(tag, sha, dry=dry)
            continue
        sha = next((at[w] for w in versions[versions.index(v):] if w in at), None)
        if sha is None:
            print('no commit for', tag)
            continue
        print('create', tag, sha[:7], '' if v in at else '(shares the next commit)')
        if not dry:
            run('gh', 'release', 'create', tag, '--target', sha, '--title', 'Hy2 Panel ' + v,
                latest, '--notes-file', '-', stdin=notes)
            if order(v) >= (0, 8, 0):
                upload_checksums(tag, sha, dry=False)
            time.sleep(2)


if __name__ == '__main__':
    main()
