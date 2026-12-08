#!/usr/bin/env python3
"""메이플스토리 이스케이프(YES24) 빈자리 체커 — 맥북에서 실제 크롬 창으로 확인.

- 설치된 Google Chrome을 띄워서 각 테마의 YES24 공연 페이지를 그냥 열어보고,
  페이지가 쓰는 것과 같은 방식으로 날짜 → 회차 → 잔여석을 읽어요.
- 봇 차단/캡차 화면이 나오면 우회하지 않고 1시간 쉬면서 알림만 보내요.
- 새로 생긴 빈자리는 checker.py 와 같은 방식(디스코드 표 이미지 등)으로 알려요.

실행:  .venv/bin/python maple_browser.py            # 계속 실행 (기본 10분 간격)
       .venv/bin/python maple_browser.py --once     # 한 번만
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

from checker import KST, load_config, notify, slot_ok

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "maple_state.json"
PROFILE = ROOT / ".chrome-profile"      # 이 알리미 전용 크롬 프로필 (내 크롬과 분리)

# 페이지 안에서 실행: 날짜 목록 → 회차 목록 → 잔여석 (요청 사이 쉬어감)
JS_SCAN = r"""
async ({perf, dates, delay}) => {
  const post = (u, d) => fetch(u, {method: 'POST',
      headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                'X-Requested-With': 'XMLHttpRequest'},
      body: new URLSearchParams(d)}).then(r => r.text());
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const out = {};
  for (const date of dates) {
    const html = await post('/NEw/Perf/Detail/Ajax/axPerfPlayTime.aspx',
                            {Type: 'calendar', IdPerf: perf, PlayDate: date.replaceAll('-', '')});
    const times = [...html.matchAll(/idTime='(\d+)' title='([^']+)'/g)];
    out[date] = [];
    for (const [, id, title] of times) {
      await sleep(delay);
      const r = await post('/New/Perf/Detail/Ajax/axPerfRemainSeat.aspx',
                           {Type: 'calendar', IdTime: id, IdLock: '0'});
      const m = r.match(/잔여\s*:\s*([^)<]+)/);
      out[date].push([title, m ? m[1].trim() : '?']);
    }
    await sleep(delay);
  }
  return out;
}
"""

JS_DATES = r"""
async (perf) => {
  const r = await fetch('/New/Perf/Sale/Ajax/axPerfDay.aspx', {method: 'POST',
      headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                'X-Requested-With': 'XMLHttpRequest'},
      body: new URLSearchParams({pGetMode: 'all', pIdPerf: perf, pIdCode: '', pIsMania: '0'})});
  const t = await r.text();
  return [...t.matchAll(/data='(\d{4}-\d{2}-\d{2})'/g)].map(m => m[1]);
}
"""


def to_hhmm(title: str) -> str:
    """'오후 12시 50분' → '12:50', '오후 1시 30분' → '13:30'"""
    m = re.search(r"(오전|오후)\s*(\d{1,2})시\s*(\d{1,2})?분?", title)
    if not m:
        return title
    h, mi = int(m.group(2)), int(m.group(3) or 0)
    if m.group(1) == "오후" and h != 12:
        h += 12
    if m.group(1) == "오전" and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}"


def is_open(remain: str) -> bool:
    if "매진" in remain or remain == "?":
        return False
    n = re.search(r"\d+", remain)
    return bool(n and int(n.group()) > 0)


def blocked(page) -> bool:
    url = page.url.lower()
    if "deny" in url or "captcha" in url:
        return True
    try:
        body = page.inner_text("body", timeout=5000)
    except Exception:  # noqa: BLE001
        return True
    return ("자동화" in body and "차단" in body) or "비정상적인 접근" in body


def scan(page, mcfg: dict, flt: dict) -> dict[str, dict]:
    """{perf_id: {"name":..., "url":..., "slots":[...]} }"""
    now = dt.datetime.now(KST)
    last_day = now.date() + dt.timedelta(days=int(flt.get("days_ahead", 14)))
    result = {}
    for perf in mcfg["perf_ids"]:
        url = f"https://ticket.yes24.com/Perf/{perf}"
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        if blocked(page):
            raise PermissionError(f"YES24가 접근을 막았어요 ({url})")
        name = page.title().replace("예스24 티켓 / ", "").replace("메이플스토리 이스케이프 : ", "메이플 ")
        dates = page.evaluate(JS_DATES, str(perf))
        dates = [d for d in dates
                 if dt.date.fromisoformat(d) <= last_day
                 and (not flt.get("weekdays") or dt.date.fromisoformat(d).weekday() in flt["weekdays"])]
        data = page.evaluate(JS_SCAN, {"perf": str(perf), "dates": dates,
                                       "delay": int(mcfg.get("delay_ms", 400))})
        slots, total = [], 0
        for d, items in data.items():
            day = dt.date.fromisoformat(d)
            for title, remain in items:
                total += 1
                hhmm = to_hhmm(title)
                if is_open(remain) and slot_ok(day, hhmm, flt, now):
                    slots.append(f"{d} {hhmm}")
        result[str(perf)] = {"name": name, "url": url, "slots": sorted(slots)}
        print(f"[{dt.datetime.now(KST):%m-%d %H:%M:%S}] {name}: 날짜 {len(dates)}일 · 회차 {total}개 · "
              f"빈자리 {len(slots)}개", flush=True)
    return result


def load_env() -> None:
    """같은 폴더의 .env (DISCORD_WEBHOOK=...) 읽기."""
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="알림 없이 출력만")
    a = ap.parse_args()
    load_env()

    from playwright.sync_api import sync_playwright

    cfg = load_config()
    mcfg, flt = cfg.get("maple", {}), cfg.get("filter", {})
    if not mcfg.get("enabled", True):
        print("config.toml 에서 [maple] enabled = false → 종료")
        return
    interval = int(mcfg.get("interval_min", 10)) * 60
    state = json.loads(STATE.read_text()) if STATE.exists() else {}

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=bool(mcfg.get("headless", False)),
            viewport={"width": 1100, "height": 800}, locale="ko-KR")
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        while True:
            started = time.time()
            try:
                result = scan(page, mcfg, flt)
                for perf, r in result.items():
                    prev = set(state.get(perf, []))
                    new = sorted(set(r["slots"]) - prev)
                    state[perf] = r["slots"]
                    if new and not a.dry_run:
                        notify(f"빈자리! {r['name']}", "", r["url"], slots=new, theme=r["name"])
                STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
            except PermissionError as e:
                print(f"[차단] {e} → 1시간 쉼", file=sys.stderr, flush=True)
                if not a.dry_run:
                    notify("메이플 체커 일시정지",
                           f"{e}\n우회하지 않고 1시간 뒤에 다시 시도할게요. "
                           "계속 막히면 config.toml 의 interval_min 을 늘려주세요.")
                if a.once:
                    break
                time.sleep(3600)
                continue
            except Exception as e:  # noqa: BLE001  (네트워크 끊김 등)
                print(f"[오류] {e}", file=sys.stderr, flush=True)
            if a.once:
                break
            time.sleep(max(60, interval - (time.time() - started)))
        ctx.close()


if __name__ == "__main__":
    main()
