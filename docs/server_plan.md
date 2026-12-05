# 서버 공부 계획: FastAPI + 해시 로그인 + 우분투 VM + Tailscale (2026-12-03)

목표: 공부(리눅스, FastAPI, 인증·보안)를 하면서 팀원 4명이 들어와 볼 수 있는 화면 서버를 만든다. 공개 서비스 배포는 아님.
8시간 = 1블록. 하루에 몇 블록을 해도 된다.

## 지키는 선

- run.py와 `.env`(키)는 윈도우에 그대로. 새 서버는 장부를 **읽기만** 하는 화면
- 작업은 장 마감 뒤나 주말에
- `tools/team_export.py`는 건드리지 않음 (팀원에게 이미 복사됨)
- 처음엔 내 장부 페이지로 연습, 6블록부터 팀 전광판도 같은 로그인 뒤로

## 블록

- [x] **1. FastAPI로 옮기기 (윈도우 localhost)** — 12-03 완료: `tools/personal_api.py`, 테스트 `tests/test_personal_api.py`
  - FastAPI 기초: 경로, 응답, 정적 파일
  - `tools/personal.py`의 주소(`/`, `/data`, `/history`, `/watch`, `/reports`, `/bars`)를 FastAPI로. 자료 함수는 그대로
  - `/bars` 입력 검사(종목 코드·날짜 형식) 유지
  - ✅ `uvicorn`의 `localhost:8000`에서 지금 페이지와 똑같이 보임
- [x] **2. 해시 로그인 + 비밀번호 찾기** — 12-03 완료: `tools/auth.py`, `tools/add_user.py`, 테스트 `tests/test_auth.py`
  - 실제로는 서명 쿠키 대신 서버 메모리 세션(무작위 토큰), scrypt + salt, 재설정 링크는 sha256만 저장·30분·한 번. 메일 설정(SMTP_*)이 없으면 링크가 서버 로그에
  - 사용자 파일: 이메일 + 비밀번호 해시 (argon2·bcrypt 또는 `hashlib.scrypt` + 사람마다 salt)
  - `/login`, `/logout`, 서명된 세션 쿠키 (`HttpOnly`, `SameSite=Lax`), 로그인 안 하면 모든 페이지 막힘
  - 5번 틀리면 잠시 잠금, 관리자용 계정 추가 스크립트 (비밀번호는 화면에 안 보이게)
  - ✅ 맞는/틀린 비번·잠금·쿠키 없는 접근 테스트 통과, 파일에 비밀번호 원문 없음
- [x] **3. 우분투 VM 기초 + 옮기기** — 12-03 완료: 공유 폴더 `qt_data`·`qt_results`(읽기 전용, /mnt), VM `.env`는 `QT_DATA`·`QT_RESULTS`만, 포트 포워딩 윈도우 8650 → VM 8000, SSH 2225 → 22(2222는 윈도우 예약 포트), 키 로그인만 (`sshd_config.d/10-no-password.conf`)
  - 사용자·권한, `apt`, SSH 키 로그인 (비밀번호 로그인 끄기)
  - 코드는 VM에서 `git clone`, 장부는 `data/` 폴더만 공유 폴더(읽기 전용) → `.env`가 VM에 안 들어감 (data 경로를 환경 변수로)
  - VM 가상환경, `uvicorn --host 0.0.0.0`, 포트 포워딩 (윈도우 8650 → VM 8000)
  - ✅ 윈도우 브라우저 `localhost:8650`에 로그인 화면, 매매 기록이 쌓이면 VM 화면에도 보임
- [x] **4. 서버답게 돌리기** — 12-03 완료: `personal-api.service`(study 사용자, on-failure 재시작, ProtectSystem=strict·ProtectHome=read-only, data만 쓰기), ufw 22·8000 (5블록에서 8000 → 80·443)
  - `systemd` 서비스 (자동 시작, 죽으면 재시작), `journalctl` 로그, 로그인 실패 기록
  - `ufw`: 22, 80, 443만
  - ✅ VM 재부팅해도 서버가 저절로 뜸, 열린 포트가 계획한 것뿐
- [x] **4.5 SQLite로 로그인 자료 (반 블록)** — 12-03 완료 (VM에서 users.json 자동 이동, 재시작 뒤 세션 유지 확인): `data/auth/auth.db`, 세션 토큰도 sha256만, 잠금은 logins 기록에서 계산, users.json은 처음 한 번 옮김
  - 표 설계: 계정, 세션, 재설정 토큰(sha256), 로그인 기록(시각·이메일·IP·성공 여부)
  - `tools/auth.py` 안쪽 저장만 `sqlite3`로 교체 (주소·화면은 그대로), `users.json` 옮기기
  - 매매 장부(CSV)와 run.py는 그대로
  - ✅ 서버를 다시 켜도 로그인 유지·잠금 유지, "최근 24시간 IP별 실패" 같은 쿼리 연습
- [x] **5. nginx + HTTPS** — 12-03 완료: 자체 인증서, 80 → 443, uvicorn은 127.0.0.1:8000만, `X-Forwarded-For`는 nginx가 덮어씀, 보안 헤더 4개(HSTS는 6블록 ts.net에서), `AUTH_SECURE_COOKIE=1`, 포트 포워딩 8443 → 443·8080 → 80
  - 리버스 프록시, 연습용 자체 인증서, HTTP → HTTPS, 쿠키 `Secure`, 보안 헤더
  - ✅ `https://`로만 열림, 쿠키 설정 세 가지 확인
- [x] **6. Tailscale로 팀원 접속** — 12-03 완료 (Funnel 방식): 휴대폰 LTE에서 열림·공인 IP 기록, 429 확인, 팀원 3명 초대·`/team` 접속, Tailscale Share 해제. 전광판 자료는 윈도우 작업 스케줄러 `quant-trader artifact export`(`artifact_export.bat`, 평일 15:50·17:30·21:00, 로그 `data/logs/artifact_export.log`)가 만들고 VM은 읽기만
  - VM·내 기기에 Tailscale, MagicDNS, `tailscale cert`로 `xxx.ts.net` HTTPS (5블록 인증서 교체)
  - 팀원 4명 초대·계정·이메일 허용 목록, 팀 전광판도 같은 로그인 뒤로
  - 12-03 코드: 역할 owner/team (`users.role`, 예전 계정은 owner로), team은 `/team`·`/team/*`·`/_blob/*`·`/me`·`/logout`만 (나머지 403). `/team`은 `data/artifact`를 읽기만, 말풍선 저장은 VM `data/team_store.json`. d3를 cdnjs에서 받으므로 CSP `script-src`에 cdnjs 추가
  - 12-03 방향 바꿈: 팀원이 Tailscale을 안 깔게 **Funnel**(인터넷 공개)로. Funnel이 HTTPS·인증서 → nginx `127.0.0.1:8080`(설정은 `deploy/nginx-personal.conf`) → uvicorn. 보호: nginx `limit_req`(로그인·찾기·재설정 IP당 1분 10번), IP 잠금(한 IP가 15분에 20번 틀리면, `auth.IP_MAX_FAILS`), 초대 링크로만 계정. fail2ban은 뺌(Funnel 뒤에선 접속이 모두 이 기계 안에서 와서 방화벽 차단이 안 먹음), CAPTCHA는 외부 서비스 키가 필요해 보류
  - ✅ 팀원이 자기 집에서 로그인해 볼 수 있음, Tailscale 밖에서는 안 보임
- [ ] **7. 구글 로그인 추가**
  - 구글 OAuth(authlib) 또는 Firebase Auth 토큰 검사 → 결과 이메일 → 2블록 허용 목록·세션 그대로
  - redirect URI로 `ts.net` 주소가 되는지 확인, 안 되면 Firebase Auth 방식
  - ✅ 구글 로그인 됨, 허용 목록 밖 메일 거절, 해시 로그인도 그대로
- [ ] **8. 마무리 점검 + 다음 결정**
  - 점검표: 비밀번호 저장, 잠금, 쿠키, HTTPS, 열린 포트, 키 노출, 접근 로그
  - 비밀번호 초기화 스크립트, 사용자 파일 백업, 장애 메모
  - PC가 꺼져도 보여야 하면 클라우드 리눅스 또는 Firebase로 이사할지 결정
  - ✅ 점검표 통과, 다음 단계 결정

- [x] **9. PC가 꺼져도 열리게 (클라우드 리눅스로 이사)** — 12-05 완료: GCP `us-central1-c` e2-micro(Standard 디스크, 스왑 2GB), 코드는 `~/workspaces/quant-trader`(링크 `~/quant-trader`), 계정·메모·복기 옮김, Funnel 주소 그대로, 휴대폰 LTE 확인, `push_server`로 218개 받음. 업데이트·운영은 `docs/cloud_setup.md` 끝
  - 12-04 **Google Cloud e2-micro**(Standard 디스크 30GB, 계속 무료)로 바꿈: 단계별 안내 `docs/cloud_setup.md`. Oracle은 예전 계정이 있어 새 가입이 막히고 그 계정 이름을 못 찾음
  - (처음 계획) **Oracle Cloud Always Free** (A1 1 OCPU·6GB). 안내: `docs/oracle_setup.md`. 3~6블록을 그대로 다시: 사용자·SSH 키, clone·venv, `deploy/personal-api.service`, `deploy/nginx-personal.conf`, Tailscale Funnel
  - 공유 폴더 대신 윈도우가 밀어 올림: `artifact_export.bat` 끝에서 `tools/push_server.py` (tar.gz → ssh)로 `data/artifact`·장부 폴더·최근 분봉·GPT 기록·`results/journal.md`. 올리기 전용 SSH 키는 `authorized_keys`의 `command=`로 `deploy/receive.sh`(압축 풀기만, 일반 파일만)에 묶음
  - VM의 `data/auth/auth.db`·`data/team_store.json`(계정·메모)를 옮기고, 같은 주소를 쓰려면 VM의 Funnel을 끈 뒤 새 서버에서 켬
  - ✅ 내 PC를 꺼도 팀원이 마지막 자료로 `/team`·`/` 를 봄

## 팀 전광판 기능 (12-03)
- 내 보드 맨 앞, 말풍선·전략 설명은 자기 것만 (`users.person`, `add_user name`)
- 내 복기 탭: '만약에'(장부 이름으로 전략을 보고 시나리오를 자동으로: `whatif.PROFILES`, 급등주 1·3분 늦게·손절 -1%, 반전 익절 +1·2%, 밤사이, 모멘텀 손절 -5·-8%, 그 밖은 예전 넷; 요약은 장부별, 볼 시나리오는 화면에서 켜고 끔(브라우저에 기억); `tools/whatif.py` → `data/artifact/whatif.csv`, 서버가 본인 것만), 거래별 메모(본인만, `data/users/<uid>/memos`)
- GPT 주간 복기: 서버에서 (`tools/gpt_review.py`, 금요일 22:00 `deploy/gpt-review.timer`). 서버 `.env`에 복기 전용 OpenAI 키(사용 한도 걸고) — "키는 윈도우에만"의 예외. 결과는 서버 `data/reviews/<uid>/<주>.json`, 본인만 봄. 살 때 GPT 근거는 owner만 (주인 PC 기록). 주간 복기·이유 찾기 모두 그 사람·장부의 전략 설명(`strategy_meta.json` + 화면에서 고친 것)을 기준으로
- 거래별 이유 찾기: 내 복기 → 거래와 메모에서 누른 거래만 열림. 차트(`/team/mine/bars?key=`, 본인 거래만) + GPT 설명(`POST /team/mine/explain`, `gpt_review.explain`). 한 번 만든 설명은 `data/reviews/<uid>/explain/`에 저장, 한 사람 하루 5번·서버 하루 30번. nginx는 이 주소만 120초 기다림

## 넘칠 때 줄이는 순서

- 5블록(자체 인증서)은 6블록 Tailscale 인증서로 대신 가능
- 7블록(구글 로그인)은 마지막으로 미뤄도 됨. 2블록 해시 로그인만으로 팀원 접속은 충분

## 막히기 쉬운 곳

- 3블록 공유 폴더 권한 (`vboxsf` 그룹)
- 6블록 팀원 쪽 Tailscale 설치 (미리 말해 두기)
- 7블록 OAuth redirect URI
