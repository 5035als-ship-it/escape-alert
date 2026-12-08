#!/usr/bin/env python3
"""방탈출 빈자리 알리미.

config.toml 에 적힌 테마들의 예약 현황을 조회해서
새로 생긴 빈자리가 있으면 ntfy / 텔레그램으로 알려줍니다.

사용법:
  python checker.py                      # 한 번 체크
  python checker.py --loop 5 --interval 60   # 60초 간격으로 5번 체크
  python checker.py --test-notify        # 알림 테스트
  python checker.py --message "내용"     # 아무 메시지나 보내기
  python checker.py --dry-run            # 알림 없이 결과만 출력
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "state.json"
UA = "Mozilla/5.0 (escape-alert; personal availability checker)"
WEEKDAY_KO = "월화수목금토일"


# ---------------------------------------------------------------- http utils
def http(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 20) -> str:
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


# ---------------------------------------------------------------- fetchers
# 각 fetcher 는 해당 날짜의 "예약 가능한 시간" 목록 ["HH:MM", ...] 을 돌려준다.
# 예약이 아직 안 열린 날이면 None.

def fetch_zeroworld(theme: dict, day: dt.date) -> list[str] | None:
    body = urllib.parse.urlencode({
        "act": "theme_time_list",
        "zizum_num": theme["zizum_num"],
        "rev_days": day.isoformat(),
        "theme_num": theme["theme_num"],
    }).encode()
    text = http("https://zeroworldkorea.com/core/res/rev.make.sel.php", body,
                {"Content-Type": "application/x-www-form-urlencoded"})
    if "choice-time__time" not in text:
        return None
    # 가능한 회차: class="choice-time__time" href=...>HH:MM</a>
    # 마감 회차:   class="choice-time__time disable">HH:MM</a>
    return re.findall(r'class="choice-time__time"\s+href="[^"]*">\s*(\d{1,2}:\d{2})', text)


NAVER_QUERY = """query hourlySchedule($scheduleParams: ScheduleParams) {
  schedule(input: $scheduleParams) { bizItemSchedule { hourly {
    unitStartTime unitBookingCount unitStock isUnitSaleDay isUnitBusinessDay
  } } } }"""


def fetch_naver(theme: dict, day: dt.date) -> list[str] | None:
    d = day.isoformat()
    payload = {
        "operationName": "hourlySchedule",
        "query": NAVER_QUERY,
        "variables": {"scheduleParams": {
            "businessTypeId": 12,
            "businessId": str(theme["business_id"]),
            "bizItemId": str(theme["item_id"]),
            "startDateTime": f"{d}T00:00:00",
            "endDateTime": f"{d}T23:59:59",
            "fixedTime": True,
            "includesHolidaySchedules": True,
        }},
    }
    text = http("https://m.booking.naver.com/graphql?opName=hourlySchedule",
                json.dumps(payload).encode(), {"Content-Type": "application/json"})
    sched = (json.loads(text).get("data") or {}).get("schedule") or {}
    hourly = (sched.get("bizItemSchedule") or {}).get("hourly")
    if not hourly:
        return None
    out = []
    for s in hourly:
        if not (s.get("isUnitSaleDay") and s.get("isUnitBusinessDay", True)):
            continue
        if (s.get("unitStock") or 0) - (s.get("unitBookingCount") or 0) > 0:
            out.append(s["unitStartTime"][11:16])
    return out


FETCHERS = {"zeroworld": fetch_zeroworld, "naver": fetch_naver}


def booking_url(theme: dict) -> str:
    if theme.get("url"):
        return theme["url"]
    if theme["type"] == "naver":
        return f"https://m.booking.naver.com/booking/12/bizes/{theme['business_id']}/items/{theme['item_id']}"
    return ""


# ---------------------------------------------------------------- notify
def notify(title: str, message: str, click: str = "", slots: list[str] | None = None,
           theme: str = "", sold_out: bool = False) -> None:
    """알림 보내기. slots 가 있으면 주말·공휴일 강조 + 표 이미지를 붙인다."""
    from render import day_label, day_tag, group_slots, render_table, text_lines

    if slots:
        message = "\n".join(text_lines(slots, sold_out))
    sent = False

    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
        headers = {"Title": _rfc2047(title), "Tags": "door,bell", "Priority": "high"}
        if click:
            headers["Click"] = click
        try:
            http(f"{server}/{urllib.parse.quote(topic)}", message.encode("utf-8"), headers)
            sent = True
        except Exception as e:  # noqa: BLE001
            print(f"[ntfy 실패] {e}", file=sys.stderr)

    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if token and chat:
        text = f"🔔 {title}\n\n{message}" + (f"\n\n👉 {click}" if click else "")
        body = urllib.parse.urlencode({"chat_id": chat, "text": text,
                                       "disable_web_page_preview": "true"}).encode()
        try:
            http(f"https://api.telegram.org/bot{token}/sendMessage", body)
            sent = True
        except Exception as e:  # noqa: BLE001
            print(f"[텔레그램 실패] {e}", file=sys.stderr)

    hook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if hook:
        try:
            send_discord(hook, title, message, click, slots, theme, sold_out)
            sent = True
        except Exception as e:  # noqa: BLE001
            print(f"[디스코드 실패] {e}", file=sys.stderr)

    if not sent:
        print("[알림 설정 없음 → 화면에만 출력]")
    print(f"=== {title}\n{message}\n{click}\n")


def send_discord(hook: str, title: str, message: str, click: str,
                 slots: list[str] | None, theme: str, sold_out: bool = False) -> None:
    from render import day_label, day_tag, group_slots, render_table

    embed: dict = {"title": (f"❌ {title}" if sold_out else f"🔔 {title}")[:256],
                   "color": 0x6B7280 if sold_out else 0xF2A623}
    if click:
        embed["url"] = click
    png = None
    if slots:
        groups = group_slots(slots)
        special = [d for d in groups if day_tag(d)]
        n_special = sum(len(groups[d]) for d in special)
        desc = (f"지난번까지 비어 있던 자리 **{len(slots)}개가 매진**됐어요" if sold_out
                else f"새 빈자리 **{len(slots)}개**")
        if special and sold_out:
            desc += f"\n(주말·공휴일 {n_special}자리 포함)"
        elif special:
            embed["color"] = 0xE5484D
            desc += f"\n🔴 **주말·공휴일 {n_special}자리!**"
        fields = []
        for day, times in groups.items():
            tag = day_tag(day)
            name = f"🔴 {day_label(day)} · {tag}" if tag else f"⚪ {day_label(day)}"
            chips = " ".join(f"~~`{t}`~~" if sold_out else f"`{t}`" for t in times)
            fields.append({"name": name[:256], "value": chips[:1024],
                           "inline": False})
        embed["fields"] = fields[:25]
        if click and not sold_out:
            desc += f"\n[👉 예약하러 가기]({click})"
        embed["description"] = desc
        png = render_table(theme or title, slots, sold_out)
        if png:
            embed["image"] = {"url": "attachment://slots.png"}
    else:
        embed["description"] = message[:4000] + (f"\n\n[👉 바로가기]({click})" if click else "")

    payload = {"username": "방탈출 빈자리 알리미", "embeds": [embed]}
    if not png:
        http(hook, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        return
    boundary = "----escapealert" + str(int(time.time() * 1000))
    parts = [
        (f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
         f'Content-Type: application/json\r\n\r\n').encode() + json.dumps(payload).encode() + b"\r\n",
        (f'--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="slots.png"\r\n'
         f'Content-Type: image/png\r\n\r\n').encode() + png + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    http(hook, b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"})


def _rfc2047(s: str) -> str:
    """HTTP 헤더에 한글 제목을 넣기 위한 인코딩 (ntfy 지원)."""
    import base64
    return "=?UTF-8?B?" + base64.b64encode(s.encode("utf-8")).decode() + "?="


# ---------------------------------------------------------------- core
def load_config() -> dict:
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:  # noqa: BLE001
            pass
    return {}


def slot_ok(day: dt.date, hhmm: str, flt: dict, now: dt.datetime) -> bool:
    if flt.get("weekdays") and day.weekday() not in flt["weekdays"]:
        return False
    if not (flt.get("time_from", "00:00") <= hhmm <= flt.get("time_to", "23:59")):
        return False
    h, m = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(h, m), KST) > now


SOLD_OUT_MIN_HOURS = 2   # 시작 2시간 안에 사라진 자리는 '예약 마감'으로 보고 매진 알림 안 함


def _split(s: str) -> tuple[dt.date, str]:
    d, t = s.split()
    return dt.date.fromisoformat(d), t


def check_once(cfg: dict, state: dict, dry_run: bool) -> dict:
    flt = cfg.get("filter", {})
    now = dt.datetime.now(KST)
    today = now.date()
    days = [today + dt.timedelta(days=i) for i in range(int(flt.get("days_ahead", 14)) + 1)]
    first_run = not state
    new_state = dict(state)

    for theme in cfg.get("themes", []):
        if not theme.get("enabled", True):
            continue
        name, fetch = theme["name"], FETCHERS[theme["type"]]
        avail: list[str] = []
        try:
            closed_streak = 0
            for day in days:
                times = fetch(theme, day)
                if times is None:          # 아직 예약 안 열린 날
                    closed_streak += 1
                    if closed_streak >= 3:  # 3일 연속 안 열렸으면 그 뒤도 안 열림
                        break
                    continue
                closed_streak = 0
                avail += [f"{day.isoformat()} {t}" for t in times if slot_ok(day, t, flt, now)]
                time.sleep(0.3)            # 예약 서버에 부담 주지 않게
        except Exception as e:  # noqa: BLE001
            print(f"[{name}] 조회 실패 → 이번 회차 건너뜀: {e}", file=sys.stderr)
            continue

        prev = set(state.get(name, []))
        new = sorted(set(avail) - prev)
        # 매진: 지난번엔 비어 있었는데 사라진 자리 (곧 시작이라 마감된 건 제외)
        soon = now + dt.timedelta(hours=SOLD_OUT_MIN_HOURS)
        gone = sorted(s for s in prev - set(avail) if slot_ok(*_split(s), flt, soon))
        new_state[name] = sorted(set(avail))
        print(f"[{now:%H:%M:%S}] {name}: 빈자리 {len(avail)}개 (새로 생김 {len(new)}개, 매진 {len(gone)}개)")

        if new and not dry_run and not (first_run and os.environ.get("QUIET_FIRST_RUN")):
            notify(f"빈자리! {name}", "", booking_url(theme), slots=new, theme=name)
        if gone and not dry_run and cfg.get("alerts", {}).get("sold_out", True):
            notify(f"매진 {name}", "", booking_url(theme), slots=gone, theme=name, sold_out=True)

    return new_state


def fmt_slot(s: str) -> str:
    d, t = s.split()
    day = dt.date.fromisoformat(d)
    return f"{day.month}/{day.day}({WEEKDAY_KO[day.weekday()]}) {t}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=1, help="몇 번 반복 체크할지")
    ap.add_argument("--interval", type=int, default=60, help="반복 간격(초)")
    ap.add_argument("--minutes", type=float, default=0, help="이 시간(분) 동안 계속 반복 체크")
    ap.add_argument("--dry-run", action="store_true", help="알림 없이 출력만")
    ap.add_argument("--test-notify", action="store_true")
    ap.add_argument("--message", help="이 메시지를 알림으로 보내고 종료")
    a = ap.parse_args()

    if a.test_notify:
        today = dt.datetime.now(KST).date()
        sample = [f"{today + dt.timedelta(days=i)} {h}" for i in range(1, 8) for h in ("11:00", "19:30")
                  if (today + dt.timedelta(days=i)).weekday() in (2, 4, 5, 6)]
        notify("[테스트] 방탈출 알리미 예시", "", "https://github.com", slots=sample,
               theme="예시 테마 (테스트 알림)")
        return
    if a.message:
        msg = "\n".join(line.strip() for line in a.message.replace("\\n", "\n").split("\n"))
        notify("방탈출 알리미", msg)
        return

    cfg = load_config()
    state = load_state()
    end = time.time() + a.minutes * 60
    i = 0
    while True:
        try:
            state = check_once(cfg, state, a.dry_run)
            STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
        except Exception as e:  # noqa: BLE001  한 번 실패해도 다음 체크는 계속
            print(f"체크 중 오류: {e}", file=sys.stderr)
        i += 1
        if a.minutes:
            if time.time() + a.interval >= end:
                break
        elif i >= a.loop:
            break
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
