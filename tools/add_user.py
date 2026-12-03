"""로그인 계정 관리 (관리자용, 서버 공부 2블록). 비밀번호는 화면에 안 보이게 두 번 입력

    python -m tools.add_user add 이메일       계정 만들기 (있으면 비밀번호 바꾸기). 새 계정은 team(팀 전광판만)
    python -m tools.add_user add 이메일 --owner   주인 계정 (모든 화면)
    python -m tools.add_user role 이메일 owner|team   역할 바꾸기 (다음 요청부터 적용)
    python -m tools.add_user name 이메일 동균         팀 전광판 이름 잇기 (자기 보드가 맨 앞, 자기 말풍선·전략 설명만 고침)
    python -m tools.add_user invite 이메일    팀원 초대: team 계정 + 비밀번호를 정하는 링크 (3일, 한 번). 링크를 팀원에게 전달
    python -m tools.add_user reset 이메일     재설정 링크 만들기 (메일 설정이 없을 때 직접 전해 줄 링크)
    python -m tools.add_user list             계정 목록
    python -m tools.add_user remove 이메일    계정 지우기

비밀번호를 바꾸거나 계정을 지우면 그 사람의 세션도 바로 끊긴다 (DB를 서버와 같이 씀, 4.5블록).
"""
import argparse
import getpass
import os
import sys

from dotenv import load_dotenv

from tools import auth

load_dotenv(auth.ROOT / '.env')                     # BASE_URL (링크 앞부분)


def link(token):
    return f"{(os.getenv('BASE_URL') or 'http://localhost:8000').rstrip('/')}/reset?token={token}"


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(prog='python -m tools.add_user', description='로그인 계정 관리')
    ap.add_argument('cmd', choices=['add', 'invite', 'reset', 'list', 'remove', 'role', 'name'])
    ap.add_argument('email', nargs='?')
    ap.add_argument('value', nargs='?', help='role: owner 또는 team, name: 전광판 이름')
    ap.add_argument('--owner', action='store_true', help='add: 주인 계정으로')
    a = ap.parse_args(argv)
    if a.cmd != 'list' and not a.email:
        ap.error('이메일을 적어 주세요')

    if a.cmd == 'list':
        users = auth.users()
        for e, created, role in users:
            print(f'{e}  {role}  {auth.person_of(e) or "(이름 없음)"}  (만든 날 {created})')
        print(f'{len(users)}명')
    elif a.cmd == 'add':
        pw = getpass.getpass('비밀번호: ')
        if pw != getpass.getpass('한 번 더: '):
            sys.exit('두 비밀번호가 다릅니다')
        try:
            auth.set_password(a.email, pw, role='owner' if a.owner else None)
        except auth.AuthError as ex:
            sys.exit(str(ex))
        print(f'{auth.normalize(a.email)} 저장 ({auth.DB})')
    elif a.cmd == 'role':
        if a.value not in auth.ROLES:
            ap.error('역할(owner 또는 team)을 적어 주세요')
        if not auth.set_role(a.email, a.value):
            sys.exit('없는 계정입니다')
        print(f'{auth.normalize(a.email)} → {a.value}')
    elif a.cmd == 'name':
        try:
            if not auth.set_person(a.email, a.value):
                sys.exit('없는 계정입니다')
        except auth.AuthError as ex:
            sys.exit(str(ex))
        print(f'{auth.normalize(a.email)} → 전광판 이름 {a.value or "(뗌)"}')
    elif a.cmd == 'invite':
        try:
            token = auth.invite(a.email)
        except auth.AuthError as ex:
            sys.exit(str(ex))
        print(f'{auth.normalize(a.email)} 초대 (team). {auth.INVITE_DAYS}일 동안 한 번 쓰는 링크: {link(token)}')
    elif a.cmd == 'reset':
        token = auth.issue_reset(a.email)
        if not token:
            sys.exit('없는 계정입니다')
        print(f'{auth.RESET_MINUTES}분 동안 한 번 쓰는 링크: {link(token)}')
    else:
        auth.remove_user(a.email)
        print(f'{auth.normalize(a.email)} 지움')


if __name__ == '__main__':
    main()
