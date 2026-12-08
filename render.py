"""알림 꾸미기: 주말·공휴일 판별, 빈자리 표 이미지(PNG) 만들기."""
from __future__ import annotations

import datetime as dt
import io
from collections import OrderedDict
from pathlib import Path

WEEKDAY_KO = "월화수목금토일"
FONT_DIR = Path(__file__).resolve().parent / "fonts"

try:  # 한국 공휴일 (대체공휴일·선거일 포함). 없으면 주말만 표시
    import holidays as _holidays
    _KR = _holidays.KR(years=range(2025, 2031))
except Exception:  # noqa: BLE001
    _KR = {}


def day_tag(day: dt.date) -> str:
    """공휴일이면 공휴일 이름, 주말이면 '주말', 평일이면 ''."""
    name = _KR.get(day) if _KR else None
    if name:
        return str(name).split(";")[0]
    if day.weekday() >= 5:
        return "주말"
    return ""


def group_slots(slots: list[str]) -> "OrderedDict[dt.date, list[str]]":
    """['2026-12-13 11:00', ...] → {date: ['11:00', ...]}"""
    out: OrderedDict[dt.date, list[str]] = OrderedDict()
    for s in sorted(slots):
        d, t = s.split()
        out.setdefault(dt.date.fromisoformat(d), []).append(t)
    return out


def day_label(day: dt.date) -> str:
    return f"{day.month}/{day.day}({WEEKDAY_KO[day.weekday()]})"


def text_lines(slots: list[str], sold_out: bool = False) -> list[str]:
    """텔레그램/ntfy용 텍스트. 주말·공휴일은 🔴로 강조."""
    lines = []
    for day, times in group_slots(slots).items():
        tag = day_tag(day)
        mark = f"🔴 {day_label(day)} [{tag}]" if tag else f"⚪ {day_label(day)}"
        lines.append(f"{'❌ ' if sold_out else ''}{mark}  {' · '.join(times)}")
    return lines


# ---------------------------------------------------------------- image
def _font(size: int, bold: bool = False):
    from PIL import ImageFont
    f = FONT_DIR / ("NanumGothic-Bold.ttf" if bold else "NanumGothic-Regular.ttf")
    try:
        return ImageFont.truetype(str(f), size)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def render_table(theme: str, slots: list[str], sold_out: bool = False) -> bytes | None:
    """빈자리 표를 PNG로. Pillow가 없으면 None."""
    try:
        from PIL import Image, ImageDraw
    except Exception:  # noqa: BLE001
        return None

    W, PAD = 760, 28
    DATE_W, TAG_W = 150, 120
    CHIP_W, CHIP_H, GAP = 76, 34, 8
    times_x = PAD + DATE_W + TAG_W
    per_line = max(1, (W - PAD - times_x) // (CHIP_W + GAP))

    groups = group_slots(slots)
    rows = []
    for day, times in groups.items():
        n_lines = (len(times) + per_line - 1) // per_line
        rows.append((day, times, max(56, n_lines * (CHIP_H + GAP) + 22)))

    HEADER = 104
    H = HEADER + sum(r[2] for r in rows) + 52
    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)

    # 헤더
    d.rectangle([0, 0, W, HEADER - 14], fill="#1F2430")
    d.text((PAD, 20), "매진 알림" if sold_out else "빈자리 알림", font=_font(16, True),
           fill="#9CA3AF" if sold_out else "#F2A623")
    d.text((PAD, 46), theme, font=_font(24, True), fill="#FFFFFF")
    special = sum(len(t) for day, t, _ in rows if day_tag(day))
    summary = (f"매진 {len(slots)}개" if sold_out else f"새 빈자리 {len(slots)}개") + (f"  ·  주말/공휴일 {special}개" if special else "")
    sw = d.textlength(summary, font=_font(15, True))
    d.text((W - PAD - sw, 24), summary, font=_font(15, True), fill="#FF8A8A" if special else "#C9CED8")

    y = HEADER
    for day, times, h in rows:
        tag = day_tag(day)
        holiday = bool(tag) and tag != "주말"
        if tag:
            d.rectangle([0, y, W, y + h], fill="#FFECEC")
            d.rectangle([0, y, 8, y + h], fill="#E5484D")
        cy = y + h // 2
        color = "#D13438" if tag else "#1F2430"
        d.text((PAD, cy), day_label(day), font=_font(20, True), fill=color, anchor="lm")
        if tag:
            label = tag if len(tag) <= 7 else tag[:7] + "…"
            tw = d.textlength(label, font=_font(13, True)) + 20
            x0 = PAD + DATE_W - 6
            d.rounded_rectangle([x0, cy - 14, x0 + tw, cy + 14], radius=14,
                                fill="#E5484D" if holiday else "#FF9F43")
            d.text((x0 + tw / 2, cy), label, font=_font(13, True), fill="#FFFFFF", anchor="mm")
        # 시간 칩
        n_lines = (len(times) + per_line - 1) // per_line
        top = cy - (n_lines * (CHIP_H + GAP) - GAP) // 2
        for i, t in enumerate(times):
            r, c = divmod(i, per_line)
            x = times_x + c * (CHIP_W + GAP)
            yy = top + r * (CHIP_H + GAP)
            d.rounded_rectangle([x, yy, x + CHIP_W, yy + CHIP_H], radius=8,
                                fill="#FFFFFF" if tag else "#F3F5F9",
                                outline="#E5484D" if tag else "#D5DAE3", width=2 if tag else 1)
            d.text((x + CHIP_W / 2, yy + CHIP_H / 2), t, font=_font(17, True),
                   fill="#9CA3AF" if sold_out else color, anchor="mm")
            if sold_out:  # 취소선
                tw = d.textlength(t, font=_font(17, True))
                d.line([x + CHIP_W / 2 - tw / 2 - 3, yy + CHIP_H / 2, x + CHIP_W / 2 + tw / 2 + 3,
                        yy + CHIP_H / 2], fill="#6B7280", width=2)
        y += h
        d.line([0, y, W, y], fill="#E6E8EE", width=1)

    d.text((PAD, H - 28), "빨간 줄 = 주말·공휴일" + ("  ·  줄 그어진 시간 = 방금 매진" if sold_out else ""), font=_font(13), fill="#8A90A0", anchor="lm")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
