# 🔔 방탈출 빈자리 알리미

GitHub Actions가 5분마다 실행돼요. 한 번 실행될 때 약 1분 30초 간격으로 3번 체크해서 **새로 빈자리가 생기면** 폰으로 알림을 보내요.

| 테마 | 매장 | 예약처 | 자동 체크 |
|---|---|---|---|
| 깜방탈출 | 제로월드 홍대점 | 제로월드 자체 예약 | ✅ |
| 게임의 법칙 | 티켓투이스케이프 | 네이버 예약 | ✅ |
| 붐붐박사의 폭죽놀이 유토피아 | 채널27 버터플라이점 | 네이버 예약 | ✅ |
| 메이플스토리 이스케이프 5종 | 메이플스토리 이스케이프 (와우산로 90) | YES24 | ⏰ 월요일 09:50 오픈 알림만 (아래 참고) |

## 설치 (10분)

### 1. 폰에 ntfy 앱 설치
- [iPhone](https://apps.apple.com/app/ntfy/id1625396347) / [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)
- 앱에서 **＋ → Subscribe to topic** 을 누르고, 남들이 못 맞힐 이름을 하나 정해요.
  - 예: `bangtal-x8k2q9`
  - 이 이름을 아는 사람은 누구나 알림을 볼 수 있으니 길고 랜덤하게 지으세요.

### 2. GitHub에 올리기
1. GitHub에서 **New repository**를 만들어요. **Public**을 추천해요(Actions 무료 무제한).
2. 이 폴더 파일을 전부 올려요. `.github` 폴더도 꼭 같이 올려야 해요.

### 3. 비밀값 등록
- 저장소에서 **Settings → Secrets and variables → Actions → New repository secret** 으로 가요.
- Name은 `NTFY_TOPIC`, Secret은 1번에서 정한 토픽 이름을 넣어요.
- **디스코드**로 받으려면 채널 설정 → 연동 → 웹후크에서 URL을 복사해서 `DISCORD_WEBHOOK`으로 등록하세요. (웹후크 URL은 비밀번호처럼 다루고 코드에 직접 적지 마세요.)
- (선택) 텔레그램으로도 받고 싶으면 `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`도 등록하세요.

### 4. 켜기
- **Actions** 탭에서 "I understand… enable"을 눌러요.
- **방탈출 빈자리 체크 → Run workflow**로 한 번 수동 실행해요.
  - 첫 실행 때는 지금 있는 빈자리 목록이 한 번 쭉 와요. 그다음부터는 **새로 생긴 자리만** 와요.

## 설정 바꾸기 — `config.toml`
- `days_ahead = 14`: 오늘부터 며칠 뒤까지 볼지 정해요.
- `weekdays = [5, 6]`: 토·일만 봐요. (월=0 … 일=6)
- `time_from = "18:00"`, `time_to = "21:00"`: 이 시간대 회차만 봐요.
- 테마를 끄려면 `enabled = false`로 바꿔요.

## 알아둘 점
- **GitHub 스케줄은 정확하지 않아요.** 5분으로 설정해도 사람 몰리는 시간엔 10~20분씩 밀릴 때가 있어요. 1분 단위로 정확하게 보고 싶으면 집 PC나 서버에서 아래처럼 돌리면 돼요.
  ```bash
  NTFY_TOPIC=내토픽 python3 checker.py --loop 100000 --interval 60
  ```
- 저장소에 60일 동안 커밋이 없으면 GitHub가 스케줄을 자동으로 꺼요. 그러면 Actions 탭에서 다시 켜면 돼요.
- Private 저장소는 월 2,000분 무료라 5분마다 돌리면 한도를 넘어요. Private으로 쓸 거면 `check.yml`의 cron을 `*/15`로, `--loop 1`로 바꾸세요.
- **메이플(YES24)** 은 봇 차단이 걸려 있어서 자동 조회를 하지 않아요. 대신 정기 예약이 열리는 **매주 월요일 10:00 직전(09:50)에 알림**을 보내요.
- 예약 서버에 부담을 주지 않도록 요청 사이에 쉬는 시간을 두고 있어요. 체크 간격을 1분보다 더 줄이지는 마세요.

## 로컬 테스트
```bash
python3 checker.py --dry-run                    # 알림 없이 현재 빈자리 출력
NTFY_TOPIC=내토픽 python3 checker.py --test-notify   # 알림 테스트
```
Python 3.11 이상이면 되고, 따로 설치할 패키지는 없어요.
