"""로그인 계정 관리 (관리자용, 서버 공부 2블록). 비밀번호는 화면에 안 보이게 두 번 입력

    python -m tools.add_user add 이메일       계정 만들기 (있으면 비밀번호 바꾸기)
    python -m tools.add_user reset 이메일     재설정 링크 만들기 (메일 설정이 없을 때 직접 전해 줄 링크)
    python -m tools.add_user list             계정 목록
    python -m tools.add_user remove 이메일    계정 지우기

켜져 있는 서버의 세션은 메모리라 여기서 비밀번호를 바꿔도 이미 로그인한 사람은 서버를 다시 켤 때까지 그대로다.
"""
import argparse
import getpass
import os
import sys

from tools import auth


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(prog='python -m tools.add_user', description='로그인 계정 관리')
    ap.add_argument('cmd', choices=['add', 'reset', 'list', 'remove'])
    ap.add_argument('email', nargs='?')
    a = ap.parse_args(argv)
    if a.cmd != 'list' and not a.email:
        ap.error('이메일을 적어 주세요')

    if a.cmd == 'list':
        users = auth.load()['users']
        for e, u in sorted(users.items()):
            print(f'{e}  (만든 날 {u.get("created", "-")})')
        print(f'{len(users)}명')
    elif a.cmd == 'add':
        pw = getpass.getpass('비밀번호: ')
        if pw != getpass.getpass('한 번 더: '):
            sys.exit('두 비밀번호가 다릅니다')
        try:
            auth.set_password(a.email, pw)
        except auth.AuthError as ex:
            sys.exit(str(ex))
        print(f'{auth.normalize(a.email)} 저장 ({auth.USERS})')
    elif a.cmd == 'reset':
        token = auth.issue_reset(a.email)
        if not token:
            sys.exit('없는 계정입니다')
        base = (os.getenv('BASE_URL') or 'http://localhost:8000').rstrip('/')
        print(f'{auth.RESET_MINUTES}분 동안 한 번 쓰는 링크: {base}/reset?token={token}')
    else:
        auth.remove_user(a.email)
        print(f'{auth.normalize(a.email)} 지움')


if __name__ == '__main__':
    main()
