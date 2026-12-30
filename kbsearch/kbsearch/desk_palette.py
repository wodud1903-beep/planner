"""바탕화면 캘린더(v1.42)의 색 — 앱 테마와 따로 고르는 위젯 전용 색 모음.

위젯은 바탕화면 위에 늘 떠 있어서 앱 창(밝게 · 어둡게 …)과 따로 고른다. 그래서 색을
theme.py 에 섞지 않고 여기 한곳에 모은다(verify_colors 의 허용 목록에 있다).

- THEMES : 바탕 · 칸 · 글자 색 한 벌씩(그레이는 지점장이 보낸 그림의 어두운 회색).
- ACCENTS: ＋ 단추 · 고른 날 테두리 같은 포인트 색.
- EVENT_COLORS: 구글 캘린더 일정 색 11가지 — colorId 1~11 의 구글 값(바꾸면 구글과 달라진다).
"""

from __future__ import annotations

# 칸 글자 · 막대 글자가 읽히는지 verify_desk_calendar 가 대비를 잰다.
THEMES: dict[str, dict] = {
    "gray": {
        "label": "그레이", "bg": "#3B3B3B", "cell": "#3D3D3D", "cell_other": "#525252",
        "cell_today": "#5A5A5A", "grid": "#5C5C5C", "text": "#F2F2F2", "sub": "#C4C4C4",
        "head": "#FFFFFF", "sun": "#FF8080", "sat": "#6CB6FF", "panel": "#3B3B3B",
        "hover": "#4A4A4A", "ring": "#FFFFFF", "ring_text": "#202020",
    },
    "black": {
        "label": "블랙", "bg": "#1C1C1E", "cell": "#202022", "cell_other": "#34343A",
        "cell_today": "#3A3A40", "grid": "#3A3A3E", "text": "#F2F2F2", "sub": "#B9B9BE",
        "head": "#FFFFFF", "sun": "#FF6B6B", "sat": "#5AAEFF", "panel": "#1C1C1E",
        "hover": "#2C2C30", "ring": "#FFFFFF", "ring_text": "#1C1C1E",
    },
    "navy": {
        "label": "네이비", "bg": "#1D2738", "cell": "#202B3E", "cell_other": "#34415A",
        "cell_today": "#3A4864", "grid": "#3A4760", "text": "#EEF2F8", "sub": "#B8C3D6",
        "head": "#FFFFFF", "sun": "#FF8585", "sat": "#70BCFF", "panel": "#1D2738",
        "hover": "#2A3650", "ring": "#FFFFFF", "ring_text": "#1D2738",
    },
    "white": {
        "label": "화이트", "bg": "#F4F4F6", "cell": "#FFFFFF", "cell_other": "#E6E7EB",
        "cell_today": "#EEF3FF", "grid": "#D5D7DE", "text": "#1E2026", "sub": "#5C606B",
        "head": "#1E2026", "sun": "#C81818", "sat": "#1450B8", "panel": "#F4F4F6",
        "hover": "#ECEDF1", "ring": "#2B2D33", "ring_text": "#FFFFFF",
    },
    "cream": {
        "label": "크림", "bg": "#F6F0E4", "cell": "#FFFBF3", "cell_other": "#ECE3D2",
        "cell_today": "#FFF1D6", "grid": "#DDD2BE", "text": "#2E271C", "sub": "#6B604E",
        "head": "#2E271C", "sun": "#B82020", "sat": "#1A52A8", "panel": "#F6F0E4",
        "hover": "#F1E8D6", "ring": "#3A3122", "ring_text": "#FFFBF3",
    },
}
THEME_ORDER = ("gray", "black", "navy", "white", "cream")

# 포인트 색 — 어두운 테마 · 밝은 테마 모두에서 ＋ 단추가 보이게 중간 밝기로 골랐다.
ACCENTS: dict[str, tuple[str, str]] = {
    "violet": ("보라", "#8B8BEA"),
    "blue": ("파랑", "#3D8BFD"),
    "green": ("초록", "#22A06B"),
    "orange": ("주황", "#F0A042"),
    "pink": ("분홍", "#E5679B"),
    "teal": ("청록", "#14A3A3"),
}
ACCENT_ORDER = ("violet", "blue", "green", "orange", "pink", "teal")

# 구글 캘린더 일정 색(colorId) — 구글 colors API 의 event 값.
EVENT_COLORS: dict[str, tuple[str, str]] = {
    "1": ("라벤더", "#7986CB"),
    "2": ("세이지", "#33B679"),
    "3": ("포도", "#8E24AA"),
    "4": ("플라밍고", "#E67C73"),
    "5": ("바나나", "#F6BF26"),
    "6": ("귤", "#F4511E"),
    "7": ("공작", "#039BE5"),
    "8": ("흑연", "#616161"),
    "9": ("블루베리", "#3F51B5"),
    "10": ("바질", "#0B8043"),
    "11": ("토마토", "#D50000"),
}

# 캘린더 색을 모를 때(구글이 안 줄 때) · 할일 막대
FALLBACK_EVENT = "#8B8BEA"
TASK_COLOR = "#5E9CF5"

LIGHT_TEXT = "#FFFFFF"
DARK_TEXT = "#1B1B1B"


def theme(name: str) -> dict:
    return THEMES.get(name) or THEMES["gray"]


def accent(name: str) -> str:
    return (ACCENTS.get(name) or ACCENTS["violet"])[1]


def _lum(h: str) -> float:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    try:
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return 0.5
    f = lambda v: v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4  # noqa: E731
    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b)


def contrast(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + .05) / (lo + .05)


def text_on(bg: str) -> str:
    """막대 바탕색 위에 올릴 글자색 — 흰 글자와 검은 글자 중 대비가 큰 쪽."""
    return LIGHT_TEXT if contrast(LIGHT_TEXT, bg) >= contrast(DARK_TEXT, bg) else DARK_TEXT


def event_color(ev: dict, cal_colors: dict) -> str:
    """일정 막대 색 — 일정에 고른 색(colorId)이 먼저, 없으면 그 캘린더 색."""
    cid = str(ev.get("color_id") or "")
    if cid in EVENT_COLORS:
        return EVENT_COLORS[cid][1]
    return cal_colors.get(ev.get("cal_id", "")) or FALLBACK_EVENT


# 숨은 오목(v1.49) 판 — 나무 판 · 검은 줄 · 흑백 돌(앱 테마와 따로, 어느 테마에서도 같은 바둑판).
# 줄 · 별점은 판 위에서 대비 7:1 이상(verify_omok 이 잰다).
OMOK_BOARD = "#DDB36B"
OMOK_LINE = "#2E200C"
OMOK_BLACK = "#1A1A1A"
OMOK_BLACK_EDGE = "#000000"
OMOK_WHITE = "#FAFAF7"
OMOK_WHITE_EDGE = "#6E6A60"
OMOK_LAST = "#E5482F"          # 마지막 수 점
OMOK_WIN = "#E5482F"           # 이긴 줄 테두리
OMOK_ONLINE = "#2E9E4F"        # 상대 접속 중 점
OMOK_OFFLINE = "#9A9A9A"

# 승리 화면(v1.53) — 오목 창 위에 덮는 어두운 막 · 큰 글씨 · 꽃가루
OMOK_FX_SHADE = "#0E0F14"      # 막(반투명으로 깐다)
OMOK_FX_TEXT = "#FFFFFF"
OMOK_FX_GOLD = "#FFD54A"       # '이겼습니다' 강조 · 사진 테두리
OMOK_FX_CONFETTI = ("#FF5A5F", "#FFD54A", "#3DDC97", "#4EA8FF", "#B07CFF", "#FF9F43")

# 당구 4구(v1.61) — 초록 천 · 나무 쿠션 · 흰 점(다이아몬드) · 공 셋 색
BIL_CLOTH = "#1F7A4D"
BIL_CLOTH_EDGE = "#17603C"
BIL_RAIL = "#6B4226"
BIL_DIAMOND = "#F4EBD0"
BIL_WHITE = "#FBFBF7"
BIL_YELLOW = "#F5C518"
BIL_RED = "#D7263D"
BIL_BALL_EDGE = "#3A3A3A"

# 판 놀이 넷(v1.85) — 리버시 · 다트 · 윷놀이 · 같은 그림 찾기. 두 사람 색(먼저 하는 사람 = 빨강 · 나중 = 파랑)은 셋이 같이 쓴다
SIDE_RED = "#D83A3A"
SIDE_BLUE = "#2B6CD4"
REV_CLOTH = "#1F7A55"
REV_LINE = "#0E4731"
DART_DARK = "#1D1D20"
DART_LIGHT = "#EFE4C8"
DART_RED = "#CF352E"
DART_GREEN = "#1F8A4E"
DART_WIRE = "#A9A9AD"
DART_RIM = "#101013"
YUT_BOARD = "#F4E6C6"
YUT_LINE = "#7A5A2E"
YUT_ROUND = "#8E5E31"          # 윷가락 등(둥근 쪽)
YUT_FLAT = "#F3DFB6"           # 윷가락 배(납작한 쪽)
CARD_BACK = "#3F569E"
CARD_BACK_LINE = "#8FA3E0"
CARD_FACE = "#FFFDF7"
CARD_EDGE = "#BDB7A6"
