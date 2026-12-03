"""클라우드 서버로 화면 자료 올리기 (서버 공부 9블록). 윈도우에서, artifact_export.bat이 전광판 자료를 만든 뒤

    python -m tools.push_server          최근 PUSH_DAYS일 안에 바뀐 분봉·GPT 기록 + 나머지 전부
    python -m tools.push_server --all    처음 한 번: 분봉·GPT 기록도 전부

.env: PUSH_HOST (예: study@1.2.3.4), PUSH_KEY (올리기 전용 키 파일 경로). PUSH_HOST가 없으면 아무것도 안 함
서버의 authorized_keys에서 이 키는 deploy/receive.sh만 실행한다 (받은 tar.gz를 ~/qt_data·~/qt_results에 풀기만).
올리는 것: data/의 artifact·장부 폴더(config.STRATEGIES)·minute·gpt, results/journal.md
안 올리는 것: .env(키), 계정 DB(data/auth), 큰 연구 자료(marcap·dart·research·minute_hist), 로그
"""
import argparse
import io
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data'
PUSH_DAYS = 3
FULL = ['artifact']                      # 늘 통째로 (작음)
RECENT = ['minute', 'gpt']               # 평소엔 최근에 바뀐 것만 (분봉은 날마다 쌓여서)


def books():
    sys.path.insert(0, str(ROOT))
    import config
    return sorted({s['book'] for s in config.STRATEGIES if s.get('book')} | {p.name for p in DATA.glob('paper_*')} | {p.name for p in DATA.glob('mock_*')})


def members(all_=False, now=None):
    """[(파일, 서버에서의 이름)] 일반 파일만"""
    since = (now or time.time()) - PUSH_DAYS * 86400
    out = []
    for name in FULL + books() + RECENT:
        base = DATA / name
        if not base.is_dir():
            continue
        for f in sorted(base.rglob('*')):
            if f.is_file() and not f.is_symlink() and (all_ or name not in RECENT or f.stat().st_mtime >= since):
                out.append((f, 'data/' + f.relative_to(DATA).as_posix()))
    journal = ROOT / 'results' / 'journal.md'
    if journal.exists():
        out.append((journal, 'results/journal.md'))
    return out


def archive(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for f, name in files:
            t.add(f, arcname=name, recursive=False)
    return buf.getvalue()


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    load_dotenv(ROOT / '.env')
    ap = argparse.ArgumentParser(prog='python -m tools.push_server', description='클라우드 서버로 화면 자료 올리기')
    ap.add_argument('--all', action='store_true', help='분봉·GPT 기록도 전부')
    a = ap.parse_args(argv)
    host, key = os.getenv('PUSH_HOST', '').strip(), os.getenv('PUSH_KEY', '').strip()
    if not host:
        print('PUSH_HOST가 없어 올리지 않음')
        return
    files = members(a.all)
    body = archive(files)
    cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=20']
    if key:
        cmd += ['-i', key]
    r = subprocess.run(cmd + [host], input=body, capture_output=True, timeout=600)
    out = (r.stdout + r.stderr).decode('utf-8', 'replace').strip()
    print(f'파일 {len(files)}개, {len(body) / 1e6:.1f}MB → {host}: {out}')
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
