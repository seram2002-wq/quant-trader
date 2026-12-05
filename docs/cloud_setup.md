# Google Cloud 무료 서버로 옮기기 (서버 공부 9블록)

목표: 내 PC가 꺼져도 팀원이 `https://study-vm.tail24bf5c.ts.net`에서 마지막 자료를 본다.
매매(run.py)·한국투자 키·팀원 자료 받기는 그대로 윈도우. 클라우드는 화면만, 자료는 윈도우가 올려 준다 (`tools/push_server.py`).
(처음엔 Oracle로 하려 했으나 예전 계정 이름을 몰라 Google Cloud로. Oracle 안내는 `docs/oracle_setup.md`, 3번 이후는 거의 같음)

```
윈도우 run.py ─ artifact_export.bat(평일 15:50·17:30·21:00) ─ push_server ──ssh(올리기 전용 키)──▶ 클라우드 ~/qt_data
                                                                       인터넷 ─ Tailscale Funnel ─ nginx ─ uvicorn ◀┘
```

## 무료로 남기는 조건 (하나라도 어기면 돈이 나감)

- 서버 **e2-micro 1대**, 리전은 **us-west1(Oregon)·us-central1·us-east1**만
- 디스크는 **Standard persistent disk 30GB 이하** (기본값 Balanced는 유료)
- 밖으로 나가는 통신 월 1GB (nginx 압축을 켜 둠. 넘어도 1GB에 약 $0.12)
- 90일 체험 크레딧이 끝나면 **Activate full account(유료 계정 전환)** 를 해야 서버가 계속 돈다. 전환해도 위 한도 안이면 0원
- **예산 알림 $1** 을 걸어 두면 무엇이든 청구가 생길 때 메일이 온다 (2번)

## 0. 윈도우에서 키 두 개 만들기 (PowerShell)

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\gcp_qt -C study
```
```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\qt_push -N '""' -C qt-push
```
- `gcp_qt`: 내가 접속하는 키 (암호 걸어도 됨). **끝의 `study`가 서버 사용자 이름이 된다** (Google이 키의 마지막 칸으로 계정을 만듦)
- `qt_push`: 작업 스케줄러가 자료를 올리는 키. 사람 없이 돌아서 암호 없음 → 서버에서 압축 풀기만 하게 묶는다 (5번)
- 이미 `qt_push`를 Oracle 때 만들었으면 두 번째는 건너뜀

## 1. 가입

- https://console.cloud.google.com → Google 계정으로 로그인 → 무료 체험 시작, 나라 대한민국, 카드 확인
- 프로젝트가 하나 만들어진다 (이름 아무거나, 예: `quant-team`)

## 2. 예산 알림 $1

왼쪽 메뉴(≡) → **결제(Billing)** → **예산 및 알림(Budgets & alerts)** → **예산 만들기**
- 금액 **$1** (또는 1,000원), 알림 50%·90%·100% 그대로 → 저장
- 알림만 오고 서버가 멈추지는 않는다. 메일이 오면 결제 → 보고서에서 무엇이 청구됐는지 본다

## 3. 서버 만들기

≡ → **Compute Engine** → **VM 인스턴스** (처음이면 "API 사용 설정"을 누르고 1~2분 기다림) → **인스턴스 만들기**

| 항목 | 값 |
|---|---|
| 이름 | `study-vm` |
| 리전 | **us-west1 (오리건)**, 영역은 아무거나 |
| 머신 구성 | 범용 → **E2** → 머신 유형 **e2-micro** (오른쪽 예상 비용에 "무료 등급" 안내가 보이면 맞음) |
| 부팅 디스크 → 변경 | 운영체제 **Ubuntu**, 버전 **Ubuntu 24.04 LTS (x86/64)**, 디스크 유형 **표준 영구 디스크(Standard)**, 크기 **30GB** |
| 방화벽 | HTTP·HTTPS 허용 **체크하지 않음** (웹은 Funnel이 밖으로 나가는 연결로 열어서 필요 없음) |
| 고급 옵션 → 보안 → SSH 키 관리 → 항목 추가 | `Get-Content $HOME\.ssh\gcp_qt.pub` 출력 한 줄 붙여 넣기 (끝이 `study`인지 확인) |

**만들기** → 목록에 뜨면 **외부 IP**를 적어 둔다 (아래 `<IP>`).
⚠️ 디스크 유형이 "균형 있는 영구 디스크(Balanced)"로 남아 있으면 유료다. 만들기 전에 한 번 더 확인.

## 4. 처음 접속 + 기본 설정

```powershell
ssh -i $HOME\.ssh\gcp_qt study@<IP>
```
(처음 접속 때 `yes` 한 번. `study`는 Google이 만들어 준 sudo 되는 계정)

시간대·패키지:
```bash
sudo timedatectl set-timezone Asia/Seoul && sudo apt update && sudo apt -y upgrade && sudo apt install -y python3-venv git nginx sqlite3
```
메모리 1GB라 pandas 설치 중에 모자랄 수 있어 **스왑 2GB** (한 번만):
```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab && free -h
```
비밀번호 로그인 꺼져 있는지 (Google 우분투는 기본이 꺼짐):
```bash
sudo sshd -T | grep -iE "^(passwordauthentication|permitrootlogin)"
```
`passwordauthentication no`면 됨.

코드·가상환경 (VM 때처럼 `git clone`. 비공개 저장소면 VM에서 쓴 토큰·키 방식 그대로):
```bash
git clone https://github.com/seram2002-wq/quant-trader.git && cd quant-trader && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && mkdir -p ~/qt_data ~/qt_results
```
(e2-micro라 설치에 10분 넘게 걸릴 수 있음)

```bash
nano ~/quant-trader/.env && chmod 600 ~/quant-trader/.env
```
`.env`에 넣을 것 (VM `.env`와 같고 경로만 다름):
```
QT_DATA=/home/study/qt_data
QT_RESULTS=/home/study/qt_results
AUTH_SECURE_COOKIE=1
BASE_URL=https://study-vm.tail24bf5c.ts.net
OPENAI_API_KEY=윈도우와 같은 키
```
키 이름만 확인: `grep -o '^[A-Z_]*=' ~/quant-trader/.env`

## 5. 올리기 전용 키 묶기

윈도우에서 `Get-Content $HOME\.ssh\qt_push.pub` 한 줄을 복사해, 서버에서:
```bash
chmod +x ~/quant-trader/deploy/receive.sh && nano ~/.ssh/authorized_keys
```
맨 아래에 한 줄 (앞부분이 이 키로는 `receive.sh`만 돌게 묶는다):
```
command="/home/study/quant-trader/deploy/receive.sh",no-port-forwarding,no-pty,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA...(복사한 내용) qt-push
```
Google 관리 도구는 콘솔에서 넣은 키 줄만 고치고 직접 넣은 줄은 남겨 두지만, 나중에 올리기가 `Permission denied`로 실패하면 이 줄이 남아 있는지 먼저 본다.

윈도우 `.env`에 두 줄 추가:
```
PUSH_HOST=study@<IP>
PUSH_KEY=C:\Users\user\.ssh\qt_push
```
처음 한 번 전부 올리기 (윈도우, quant-trader 폴더에서):
```powershell
.venv\Scripts\python.exe -m tools.push_server --all
```
`파일 950개 … 받음 950개` 비슷하게 나오면 성공. 이후는 `artifact_export.bat`이 하루 세 번 최근 것만 올린다.

## 6. 서비스·nginx·복기 타이머

```bash
cd ~/quant-trader && sudo cp deploy/personal-api.service deploy/gpt-review.* /etc/systemd/system/ && sudo cp deploy/nginx-personal.conf /etc/nginx/sites-available/personal && sudo ln -sf /etc/nginx/sites-available/personal /etc/nginx/sites-enabled/personal && sudo rm -f /etc/nginx/sites-enabled/default && sudo nginx -t && sudo systemctl reload nginx && sudo systemctl daemon-reload && sudo systemctl enable --now personal-api gpt-review.timer
```
확인: `systemctl status personal-api --no-pager | head -5` 이 `active (running)`

## 7. 계정·메모·복기 옮기기 (VM → 윈도우 → 클라우드)

VM에서 서버를 멈춘다 (DB가 쓰는 중이 아니게):
```bash
sudo systemctl stop personal-api gpt-review.timer
```
윈도우 PowerShell (임시 폴더에 받았다가 올리고 지운다. 비밀번호 해시가 들어 있음):
```powershell
$t = New-Item -ItemType Directory -Force "$env:TEMP\qt_move"; scp -P 2225 -r study@127.0.0.1:quant-trader/data/auth study@127.0.0.1:quant-trader/data/team_store.json study@127.0.0.1:quant-trader/data/reviews $t
```
```powershell
scp -i $HOME\.ssh\gcp_qt -r "$t\auth" "$t\team_store.json" "$t\reviews" study@<IP>:quant-trader/data/; Remove-Item -Recurse -Force $t
```
클라우드에서:
```bash
sudo systemctl restart personal-api && cd ~/quant-trader && .venv/bin/python -m tools.add_user list
```
네 계정이 보이면 성공.

## 8. 주소 넘기기 (Tailscale Funnel)

VM에서 Funnel을 끄고 tailnet에서 빠진다:
```bash
sudo tailscale funnel reset && sudo tailscale logout
```
Tailscale 관리 화면(login.tailscale.com) → Machines에서 예전 `study-vm`이 남아 있으면 **Remove** (같은 이름을 새 서버가 쓰게).

클라우드에서:
```bash
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up --hostname=study-vm
```
나오는 링크를 열어 승인 → 관리 화면에서 새 `study-vm`의 **⋯ → Disable key expiry** →
```bash
sudo tailscale funnel --bg 8080
```
주소가 그대로라 팀원은 아무것도 안 바꿔도 된다. 이름이 `study-vm-1`처럼 바뀌었으면 예전 기계를 지우고 `sudo tailscale set --hostname=study-vm`.

## 9. 확인

1. 휴대폰 LTE에서 주소 열기 → 로그인 → `/team`·내 복기
2. 클라우드에서 `journalctl -u personal-api -n 5 --no-pager | grep 로그인` → 휴대폰 공인 IP
3. 윈도우 `data\logs\artifact_export.log` 끝에 `받음 …개` (다음 15:50 이후)
4. **내 PC를 끈 상태**에서 팀원(또는 휴대폰)이 열리는지 ← 9블록 목표
5. 며칠 뒤 결제 → 보고서에서 청구 0원인지 확인
6. 확인되면 VM은 꺼도 됨 (VirtualBox 포트 포워딩·공유 폴더도 정리)

백업 (가끔, 윈도우에서): 계정·메모·복기만 받아 두면 된다 (장부 자료는 윈도우에 원본이 있음)
```powershell
scp -i $HOME\.ssh\gcp_qt -r study@<IP>:quant-trader/data/auth study@<IP>:quant-trader/data/team_store.json study@<IP>:quant-trader/data/reviews D:\backup\qt\
```

## 이사 뒤 운영 (12-05부터 이 구조)

실제로는 `us-central1-c`, 코드는 `~/workspaces/quant-trader`(링크 `~/quant-trader`라 위 명령 그대로 됨).

**화면·서버 코드를 고친 뒤** (윈도우에서 커밋·`git push` → 서버에서):
```bash
cd ~/quant-trader && git pull && sudo systemctl restart personal-api && systemctl is-active personal-api
```
- `requirements.txt`가 바뀌었으면 restart 전에 `.venv/bin/pip install -r requirements.txt`
- `deploy/nginx-personal.conf`가 바뀌었으면 6번의 nginx 부분(`cp … && sudo nginx -t && sudo systemctl reload nginx`)
- `deploy/*.service`·`*.timer`가 바뀌었으면 6번의 `cp`·`daemon-reload` 다시
- 전광판 자료(CSV·JSON)만 바뀐 건 할 일 없음: `artifact_export.bat`이 평일 15:50·17:30·21:00에 올림

**가끔 볼 것**
- 올리기: 윈도우 `data\logs\artifact_export.log` 끝에 `받음 …개`
- 서버 상태: `systemctl is-active personal-api nginx tailscaled gpt-review.timer; free -h | head -2`
- 청구: 결제 → 보고서가 0원인지 (한 달에 한 번)
- 90일 체험이 끝나기 전에 Activate full account

## 막히면

- 인스턴스 만들기에서 e2-micro가 유료로 표시됨 → 리전이 us-west1/us-central1/us-east1인지, 디스크가 Standard인지
- `ssh: Permission denied (publickey)` → 3번 SSH 키 줄 끝이 `study`인지, `-i $HOME\.ssh\gcp_qt`를 붙였는지
- `pip install` 중 멈추거나 `Killed` → 스왑이 켜졌는지 `free -h`
- 90일 뒤 서버가 멈춤 → 결제에서 Activate full account
