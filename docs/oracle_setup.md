# Oracle Cloud Always Free로 서버 옮기기 (서버 공부 9블록)

목표: 내 PC가 꺼져도 팀원이 `https://study-vm.tail24bf5c.ts.net`에서 마지막 자료를 본다.
매매(run.py)·키·팀원 자료 받기는 그대로 윈도우. 클라우드는 화면만, 자료는 윈도우가 올려 준다 (`tools/push_server.py`).

```
윈도우 run.py ─ artifact_export.bat(평일 15:50·17:30·21:00) ─ push_server ──ssh(올리기 전용 키)──▶ 클라우드 ~/qt_data
                                                                       인터넷 ─ Tailscale Funnel ─ nginx ─ uvicorn ◀┘
```

## 0. 윈도우에서 키 두 개 만들기 (PowerShell)

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\oracle_qt -C oracle-admin
```
```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\qt_push -N '""' -C qt-push
```
- `oracle_qt`: 내가 접속하는 키 (암호 걸어도 됨)
- `qt_push`: 작업 스케줄러가 자료를 올리는 키. 사람 없이 돌아서 암호 없음 → 서버에서 압축 풀기만 하게 묶는다 (4번)

## 1. 가입

- https://www.oracle.com/cloud/free/ → 가입. **홈 리전은 나중에 못 바꾼다**: South Korea Central (Seoul) 또는 North (Chuncheon).
  12-04 가입 때는 한국 리전이 목록에 없어 **Japan Central (Osaka)** 로 함 (화면·자료 올리기만 하므로 지연 차이는 거의 없음)
- 카드 확인(소액 승인 후 취소)이 있다. 유료 전환(Upgrade)은 하지 않는다 → Always Free 자원만 쓰면 돈이 안 나감

## 2. 서버 만들기

Compute → Instances → Create instance
- 이미지: **Canonical Ubuntu 24.04**
- 모양(Shape): **Ampere VM.Standard.A1.Flex, 1 OCPU · 6GB** (Always Free 한도 안)
  - "Out of capacity"가 뜨면: 다른 시간에 다시, 다른 Availability Domain, 그래도 안 되면 AMD **VM.Standard.E2.1.Micro**(1GB, 역시 무료)
- 네트워크: 새 VCN·공용 서브넷, 공용 IPv4 할당
- SSH 키: `oracle_qt.pub` 올리기 (`Get-Content $HOME\.ssh\oracle_qt.pub`)
- 만들어지면 공용 IP를 적어 둔다 (아래 `<IP>`)

⚠️ Oracle은 7일 동안 CPU·네트워크(·A1은 메모리) 사용이 아주 낮은 무료 서버를 **회수할 수 있다**고 안내한다. 메일 경고가 오면 확인하고,
계정 DB 백업(7번)을 해 둔다. 장부 자료는 윈도우에서 다시 올리면 되므로 잃는 건 계정·메모·복기뿐.

## 3. 처음 접속 + 기본 설정

```powershell
ssh -i $HOME\.ssh\oracle_qt ubuntu@<IP>
```
```bash
sudo timedatectl set-timezone Asia/Seoul && sudo apt update && sudo apt -y upgrade && sudo apt install -y python3-venv git nginx sqlite3
```
```bash
sudo adduser --disabled-password --gecos "" study && sudo mkdir -p /home/study/.ssh && sudo cp ~/.ssh/authorized_keys /home/study/.ssh/ && sudo chown -R study:study /home/study/.ssh && sudo chmod 700 /home/study/.ssh && sudo chmod 600 /home/study/.ssh/authorized_keys
```
```bash
sudo sshd -T | grep -iE "^(passwordauthentication|permitrootlogin)"
```
`passwordauthentication no`가 아니면 3블록처럼 `/etc/ssh/sshd_config.d/10-no-password.conf`를 만든다.
웹은 Funnel(밖으로 나가는 연결)로 열리므로 Oracle 보안 목록(Security List)에 80·443을 열 필요가 없다. 22만 열린 기본 그대로.

이제 `study`로:
```powershell
ssh -i $HOME\.ssh\oracle_qt study@<IP>
```
```bash
git clone <이 저장소 주소> quant-trader && cd quant-trader && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && mkdir -p ~/qt_data ~/qt_results
```
```bash
nano ~/quant-trader/.env && chmod 600 ~/quant-trader/.env
```
`.env`에 넣을 것 (VM `.env`와 같고 경로만 다름):
```
QT_DATA=/home/study/qt_data
QT_RESULTS=/home/study/qt_results
AUTH_SECURE_COOKIE=1
BASE_URL=https://study-vm.tail24bf5c.ts.net
OPENAI_API_KEY=복기 전용 키
```

## 4. 올리기 전용 키 묶기

윈도우에서 `Get-Content $HOME\.ssh\qt_push.pub` 한 줄을 복사해, 서버(`study`)에서:
```bash
chmod +x ~/quant-trader/deploy/receive.sh && nano ~/.ssh/authorized_keys
```
맨 아래에 한 줄 (앞부분이 이 키로는 `receive.sh`만 돌게 묶는다):
```
command="/home/study/quant-trader/deploy/receive.sh",no-port-forwarding,no-pty,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA...(복사한 내용) qt-push
```
윈도우 `.env`에 두 줄 추가:
```
PUSH_HOST=study@<IP>
PUSH_KEY=C:\Users\user\.ssh\qt_push
```
처음 한 번 전부 올리기 (윈도우):
```powershell
.venv\Scripts\python.exe -m tools.push_server --all
```
`파일 950개 … 받음 950개` 비슷하게 나오면 성공. 이후는 `artifact_export.bat`이 하루 세 번 최근 것만 올린다.

## 5. 서비스·nginx·복기 타이머

```bash
cd ~/quant-trader && sudo cp deploy/personal-api.service deploy/gpt-review.* /etc/systemd/system/ && sudo cp deploy/nginx-personal.conf /etc/nginx/sites-available/personal && sudo ln -sf /etc/nginx/sites-available/personal /etc/nginx/sites-enabled/personal && sudo rm -f /etc/nginx/sites-enabled/default && sudo nginx -t && sudo systemctl reload nginx && sudo systemctl daemon-reload && sudo systemctl enable --now personal-api gpt-review.timer
```

## 6. 계정·메모·복기 옮기기 (VM → 윈도우 → 클라우드)

VM에서 서버를 멈춘다 (DB가 쓰는 중이 아니게):
```bash
sudo systemctl stop personal-api gpt-review.timer
```
윈도우 PowerShell (임시 폴더에 받았다가 올리고 지운다. 비밀번호 해시가 들어 있음):
```powershell
$t = New-Item -ItemType Directory -Force "$env:TEMP\qt_move"; scp -P 2225 -r study@127.0.0.1:quant-trader/data/auth study@127.0.0.1:quant-trader/data/team_store.json study@127.0.0.1:quant-trader/data/reviews $t
```
```powershell
scp -i $HOME\.ssh\oracle_qt -r "$t\auth" "$t\team_store.json" "$t\reviews" study@<IP>:quant-trader/data/; Remove-Item -Recurse -Force $t
```
(`reviews`가 아직 없으면 그 부분만 빼고)
클라우드에서 `sudo systemctl restart personal-api && .venv/bin/python -m tools.add_user list`로 네 계정 확인.

## 7. 주소 넘기기 (Tailscale Funnel)

VM에서 Funnel을 끄고 tailnet에서 빠진다:
```bash
sudo tailscale funnel reset && sudo tailscale logout
```
Tailscale 관리 화면 Machines에서 예전 `study-vm`이 남아 있으면 지운다 (같은 이름을 새 서버가 쓰게).

클라우드에서:
```bash
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up --hostname=study-vm
```
링크로 승인 → 관리 화면에서 새 `study-vm`의 **Disable key expiry** → 
```bash
sudo tailscale funnel --bg 8080
```
주소가 그대로라 팀원은 아무것도 안 바꿔도 된다.

백업 (가끔, 윈도우에서): 계정·메모·복기만 받아 두면 된다
```powershell
scp -i $HOME\.ssh\oracle_qt -r study@<IP>:quant-trader/data/auth study@<IP>:quant-trader/data/team_store.json study@<IP>:quant-trader/data/reviews D:\backup\qt\
```

## 8. 확인

1. 휴대폰 LTE에서 주소 열기 → 로그인 → `/team`·내 복기
2. 클라우드에서 `journalctl -u personal-api -n 5 --no-pager | grep 로그인` → 휴대폰 공인 IP
3. 윈도우 `data\logs\artifact_export.log` 끝에 `받음 …개` (다음 15:50 이후)
4. **내 PC를 끈 상태**에서 팀원(또는 휴대폰)이 열리는지 ← 9블록 목표
5. 확인되면 VM은 꺼도 됨 (VirtualBox 포트 포워딩·공유 폴더도 정리)
