"""라이트/다크 테마 팔레트 + 전역 스타일시트 생성.

기본 : 밝고 연한 라벤더 워크스페이스(v1.22 — 플로우 같은 왼쪽 메뉴와 함께)
따뜻한: 크림톤
다크  : 중성 회색
"""

from __future__ import annotations

# 기본(밝은 연보라) — v1.22.0. "플로우처럼 밝고 연하게, 깔끔한 나만의 워크스페이스".
# 바탕은 아주 연한 라벤더 회색, 그 위에 거의 흰 카드가 뜨고, 포인트만 연보라다.
# ⚠️ 밝게 만들 때 **테두리·격자는 같이 올리지 않는다.** 같이 올리면 면이
#    녹아 붙어 표와 달력의 칸이 안 보인다. 테두리는 패널 대비 1.30 을 지킨다.
#    (달력 칸 색 chip1~4·오늘·내일은 그대로 둔다 — 지금 색이 마음에 든다고 하셨다)
# topbar / topbar_text 는 이제 **왼쪽 메뉴(사이드바)** 의 바탕·글자다(상단바는 없앴다).
LIGHT = {
    "topbar": "#FBFBFE",        # 왼쪽 메뉴 바탕 — 카드와 같은 흰 결
    "topbar_text": "#252839",
    "window_bg": "#F3F4F9",     # 전체 배경 — 아주 연한 라벤더 회색
    "panel_bg": "#FDFDFF",      # 카드·패널 — 거의 흰색
    "text": "#252839",
    "subtext": "#575D76",
    "accent": "#6A5AE0",        # 연보라 포인트
    "border": "#D3D6E4",
    "header_bg": "#F5F5FA",
    "select_bg": "#ECE9FD",
    "select_text": "#221A5C",
    "nav_sel_text": "#4434B8",  # 고른 메뉴의 글자·아이콘
    "primary": "#5B4BD6",       # 채운 주 단추(＋ 할일 추가) — 흰 글자
    "primary_hover": "#4C3CC4",
    "btn_bg": "#FCFCFF",
    "btn_hover": "#F0EFFB",
    "btn_pressed": "#E3E0F8",
    "input_bg": "#FFFFFF",      # 입력창 — 순백이라 칠 곳이 또렷하다
    "grid": "#E0E2ED",
    "tab_bg": "#EEEFF7",
    "today": "#FFC98A",
    "tomorrow": "#FFF2A8",
    "row_text": "#1A2430",     # 강조행 글자색
    "brief_bg": "#F6F5FD",
    "brief_text": "#252839",
    "status_ok": "#2E7D32",
    "status_bad": "#C0392B",
    "scroll": "#CDD0DF",
    "scroll_hover": "#B3B7CB",
    "day_sat": "#1257C7",   # 달력 토요일 숫자 — 또렷한 파랑
    "day_sun": "#D01B1B",   # 달력 일요일·공휴일 숫자 — 또렷한 빨강
    "chip_text": "#1B2B3A",
    "chip1": "#BBD6F2",
    "chip2": "#C9E6C9",
    "chip3": "#F6DCC0",
    "chip4": "#DCD3F0",
}

# 다크: **남색빛을 뺀 중성 회색**. R·G·B 를 같은 값으로 두어 어느 화면에서도
# 푸른 기가 돌지 않는다(예전 #101216 은 B 가 R 보다 6 높아 남색으로 보였다).
# 파랑은 포인트(accent)와 선택 배경에만 남긴다.
#
# 이 정도로 어두우면 배경끼리의 밝기 차가 물리적으로 압축된다. 그래서 면 구분은
# 밝기 대신 **테두리**가 맡는다 — border 를 패널 대비 1.40 으로 뒀다.
# 글자 대비는 본문 7:1(17:1 나옴), 나머지 4.5:1 을 지킨다.
DARK = {
    "topbar": "#141414",
    "topbar_text": "#F5F5F5",
    "window_bg": "#0A0A0A",     # 가장 아래 바탕
    "panel_bg": "#141414",      # 그 위에 뜨는 패널·카드
    "text": "#F5F5F5",
    "subtext": "#9A9A9A",
    "accent": "#4593FC",        # 포인트 파랑 — 포커스·선택·링크
    "border": "#303030",        # 면을 가르는 몫이라 뚜렷하게
    "header_bg": "#1F1F1F",
    "select_bg": "#1E3A5F",     # 선택만 파란 기가 돌게
    "select_text": "#DCEBFF",
    "nav_sel_text": "#DCEBFF",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "btn_bg": "#1F1F1F",
    "btn_hover": "#2A2A2A",
    "btn_pressed": "#353535",
    "input_bg": "#0A0A0A",
    "grid": "#242424",
    "tab_bg": "#141414",
    "today": "#A05716",
    "tomorrow": "#7A6A1E",
    "row_text": "#FFFFFF",
    "brief_bg": "#141414",
    "brief_text": "#F5F5F5",
    "status_ok": "#2BC47D",
    "status_bad": "#FF5A66",
    "scroll": "#333333",
    "scroll_hover": "#454545",
    "day_sat": "#6FB0FF",
    "day_sun": "#FF7A85",
    "chip_text": "#F5F5F5",
    "chip1": "#1E3A5F",
    "chip2": "#1A4038",
    "chip3": "#4A3620",
    "chip4": "#332C50",
}

# 따뜻한 크림톤 — 가계부 앱 같은 부드러운 느낌 (오래 봐도 눈이 편하다)
WARM = {
    "topbar": "#FDF6EE",        # 왼쪽 메뉴 바탕
    "topbar_text": "#4A3B2F",
    "window_bg": "#FBF3EA",
    "panel_bg": "#FFFBF6",
    "text": "#4A3B2F",
    "subtext": "#7A6653",       # 흐린 글자도 4.5:1 (왼쪽 메뉴의 작은 글씨가 읽히게)
    "accent": "#E08A5C",
    "border": "#E6D5C3",
    "header_bg": "#F6E8DA",
    "select_bg": "#F8DFC8",
    "select_text": "#4A3B2F",
    "nav_sel_text": "#8E4419",
    "primary": "#A9502A",
    "primary_hover": "#934522",
    "btn_bg": "#F6E9DC",
    "btn_hover": "#F0DECB",
    "btn_pressed": "#E8D2B9",
    "input_bg": "#FFFCF8",
    "grid": "#EADBCB",
    "tab_bg": "#F3E3D3",
    "today": "#F7C08A",
    "tomorrow": "#FBEAB4",
    "row_text": "#3D2F24",
    "brief_bg": "#F7ECE0",
    "brief_text": "#4A3B2F",
    "status_ok": "#4C8C4A",
    "status_bad": "#C0562F",
    "scroll": "#DFCBB6",
    "scroll_hover": "#CBB49C",
    "day_sat": "#14509E",
    "day_sun": "#C42B1C",
    "chip_text": "#40312A",
    "chip1": "#F6D9BE",
    "chip2": "#E9DFC7",
    "chip3": "#F3CDBF",
    "chip4": "#E2D7C4",
}







# 이름 → (표시이름, 팔레트, 어두운 테마인가)
# 세 가지만 둔다. 여러 벌을 늘려 봐야 고르는 데 시간만 들고, 화면마다 대비를
# 다시 재야 해서 손이 많이 간다.
THEMES = {
    "light": ("기본 (밝은 연보라)", LIGHT, False),
    "warm": ("따뜻한 크림", WARM, False),
    "dark": ("다크", DARK, True),
}
THEME_ORDER = ("light", "warm", "dark")

# 없앤 테마를 쓰던 설정 파일이 들어와도 화면이 안 깨지게 갈아탈 곳을 정해 둔다.
# (설정은 다른 PC 로도 동기화돼서, 아직 옛 버전을 쓰는 PC 가 보낼 수 있다)
_RETIRED = {"ivory": "warm", "peach": "warm", "sage": "light",
            "mint": "light", "violet": "light", "midnight": "dark"}

_current = LIGHT
_is_dark = False
_name = "light"


def set_theme(theme) -> None:
    """테마 지정. 이름(str) 또는 예전 방식의 다크 여부(bool) 를 받는다."""
    global _current, _is_dark, _name
    if isinstance(theme, bool):                 # 구버전 호출 호환
        theme = "dark" if theme else "light"
    key = str(theme or "light").strip().lower()
    key = _RETIRED.get(key, key)            # 없앤 테마는 가장 가까운 것으로
    if key not in THEMES:
        key = "light"
    _name, (_, pal, dark) = key, THEMES[key]
    _current = pal
    _is_dark = dark


def theme_name() -> str:
    return _name


def is_dark() -> bool:
    return _is_dark


def chip_colors() -> list:
    """캘린더 칸에 일정을 칠할 때 쓰는 색 (여러 개면 번갈아 쓴다)."""
    return [_current.get(f"chip{i}", _current.get("select_bg", "#DDD"))
            for i in range(1, 5)]


# 브리핑처럼 '한눈에 들어와야 하는' 화면에서 쓰는 진한 강조색.
# 팔레트마다 따로 두면 5벌을 관리해야 해서, 밝은/어두운 두 벌만 둔다.
_STRONG = {
    # 밝은 테마: 주황만 한 단계 낮췄다 — 배지 위에서 3.5:1 밖에 안 나왔다
    False: {"blue": "#2C6FB5", "green": "#2E7D32", "red": "#C0392B",
            "orange": "#A35F0D", "violet": "#6247D6", "gray": "#5A6B7C"},
    # 다크는 어두운 바탕에 얹히므로 밝은 쪽으로 올린다(패널 대비 6:1 이상).
    True: {"blue": "#5AA0FF", "green": "#3FD69A", "red": "#FF6B78",
           "orange": "#FFB55C", "violet": "#A78BFA", "gray": "#A5AEBA"},
}
_STRONG_BG = {
    # 배지를 조금 밝혀 그 위의 글자가 4.5:1 을 넘게 했다(예전엔 3.5~4.5)
    False: {"blue": "#EBF3FB", "green": "#EBF6EC", "red": "#FCE8E5",
            "orange": "#FDF5EA", "violet": "#E6E1FB", "gray": "#E7ECF1"},
    True: {"blue": "#16324F", "green": "#123A2C", "red": "#40202A",
           "orange": "#402C15", "violet": "#2C2545", "gray": "#262B33"},
}


def strong(name: str) -> str:
    """진한 강조 글자색 (blue/green/red/orange/violet/gray)."""
    return _STRONG[_is_dark].get(name, c("text"))


def strong_bg(name: str) -> str:
    """강조색과 짝이 되는 옅은 배경색 (건수 배지 등)."""
    return _STRONG_BG[_is_dark].get(name, c("panel_bg"))


# 표의 **줄 전체**를 칠하는 색 (고객관리의 진행현황 — 출고·발주·취소·진행보류).
# 배지 배경(_STRONG_BG)은 너무 옅어 줄로 깔면 구분이 안 됐다. 한 단계 진하게 두되
# 본문 글자는 어느 테마에서든 8.5:1 이상 나오게 골랐다(verify_dark 가 지킨다).
_ROW_TINT = {
    # yellow — 정산 현황 '최근 수정' 이 오늘인 칸(v1.70.0)
    False: {"blue": "#DCEBFA", "green": "#DDF2DF", "red": "#FBE0DD",
            "gray": "#E6E9EE", "yellow": "#FFF1A8"},
    True: {"blue": "#1B3350", "green": "#173A2B", "red": "#43222A",
           "gray": "#2A2F36", "yellow": "#3E360C"},
}


def row_tint(name: str) -> str:
    """줄 전체에 까는 연한 색. 모르는 이름이면 빈 값(칠하지 않는다)."""
    return _ROW_TINT[_is_dark].get(name, "")


# 색을 가득 채운 단추(멘트복사의 [상담후]·[부재중] 등)에 쓰는 바탕색.
#
# strong() 을 그대로 못 쓴다 — strong() 은 '패널 위에 얹는 글자색' 이라 밝은데,
# 그 위에 흰 글자를 올리면 3:1 대로 떨어져 안 읽힌다. 채움색은 반대로 **충분히
# 진해야** 한다. 그래서 테마별로 나누지 않고 한 벌만 둔다 — 9가지 테마 모두에서
# 흰 글자 4.5:1 이상, 패널과도 3:1 이상 떨어지는 값으로 골랐다.
# 빨강·보라는 넣지 않았다. 두 조건(흰 글자 4.5 / 어두운 패널과 3.0)을 같이
# 만족하는 폭이 4.50 언저리로 아주 좁아, 조금만 손봐도 깨진다. 지금 쓰는 곳도
# 없다. 필요해지면 그때 그 화면의 바탕에 맞춰 고르는 편이 안전하다.
# amber 는 멘트복사 [명함복사](v1.36) — 흰 글자 5.0:1 · 어두운 패널과도 3:1 넘게.
_FILL = {"blue": "#2563EB", "teal": "#0F766E", "green": "#15803D", "amber": "#B45309"}
_FILL_HOVER = {"blue": "#1D4ED8", "teal": "#0B6E66", "green": "#146B33", "amber": "#9A4708"}


def fill(name: str) -> str:
    """색을 채운 단추의 바탕색 (그 위에는 흰 글자를 올린다)."""
    return _FILL.get(name, c("accent"))


def fill_hover(name: str) -> str:
    return _FILL_HOVER.get(name, c("btn_hover"))


def fill_text() -> str:
    """채운 색 위에 올리는 글자색.

    _FILL 값들은 **흰 글자 4.5:1** 을 만족하도록 고른 것이다(verify_colors 가
    지킨다). 그래서 테마와 상관없이 흰색이다. 화면 코드가 흰색을 직접 적지
    않도록 여기로 한 번 모은다.
    """
    return "#FFFFFF"


def c(key: str) -> str:
    return _current.get(key, "#000000")


def palette():
    """현재 테마에 맞는 QPalette.

    스타일시트가 닿지 않는 표면(스크롤 영역 뷰포트, 툴팁, 일부 기본 대화상자 등)은
    팔레트 색으로 그려진다. 이걸 지정하지 않으면 **윈도우 시스템 테마(다크)** 가
    그대로 새어 나와 밝은 테마인데 배경만 어두워지는 문제가 생긴다.
    """
    from PySide6.QtGui import QColor, QPalette

    p = _current
    pal = QPalette()
    win = QColor(p["window_bg"])
    base = QColor(p["input_bg"])
    text = QColor(p["text"])
    btn = QColor(p["btn_bg"])
    sel = QColor(p["select_bg"])
    seltxt = QColor(p["select_text"])

    pal.setColor(QPalette.Window, win)
    pal.setColor(QPalette.WindowText, text)
    pal.setColor(QPalette.Base, base)
    pal.setColor(QPalette.AlternateBase, QColor(p["panel_bg"]))
    pal.setColor(QPalette.Text, text)
    pal.setColor(QPalette.Button, btn)
    pal.setColor(QPalette.ButtonText, text)
    pal.setColor(QPalette.Highlight, sel)
    pal.setColor(QPalette.HighlightedText, seltxt)
    pal.setColor(QPalette.ToolTipBase, QColor(p["panel_bg"]))
    pal.setColor(QPalette.ToolTipText, text)
    pal.setColor(QPalette.PlaceholderText, QColor(p["subtext"]))
    pal.setColor(QPalette.Link, QColor(p["accent"]))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(p["subtext"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(p["subtext"]))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(p["subtext"]))
    return pal


def apply_to_app(app) -> None:
    """앱 전체에 현재 테마(스타일시트 + 팔레트 + 색상 스킴)를 적용."""
    app.setStyleSheet(qss())
    app.setPalette(palette())
    # Qt 6.8+ : 창 제목표시줄까지 테마에 맞춘다(없는 버전이면 조용히 넘어감)
    try:
        from PySide6.QtCore import Qt
        scheme = Qt.ColorScheme.Dark if _is_dark else Qt.ColorScheme.Light
        app.styleHints().setColorScheme(scheme)
    except Exception:
        pass


def qss() -> str:
    p = _current
    return f"""
/* 기본 글자를 굵게 — 맑은 고딕은 Regular 와 Bold 두 벌뿐이라 600 이상이어야
   실제로 Bold 로 그려진다. 어두운 화면에서 가는 획이 번져 보이던 것이 걷힌다. */
QWidget {{ font-family: 'Malgun Gothic'; font-weight: 600; color: {p['text']}; }}
QMainWindow, QWidget#central {{ background: {p['window_bg']}; }}
QPushButton {{
    background: {p['btn_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 5px 14px;
    color: {p['text']};
}}
QPushButton:hover {{ background: {p['btn_hover']}; }}
QPushButton:pressed {{ background: {p['btn_pressed']}; }}
/* 기본 동작(저장·확인) 단추는 포인트색 테두리를 두껍게 — 어두운 화면에서
   1px 은 거의 안 보였다. 안을 채우지 않는 이유: 밝은 파랑 위의 흰 글자는
   대비가 3:1대로 떨어져 되레 읽기 나빠진다. */
QPushButton:default {{ border: 2px solid {p['accent']}; padding: 4px 13px; }}
QPushButton:disabled {{ color: {p['subtext']}; background: {p['panel_bg']}; }}
QLineEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit, QTextEdit {{
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 4px 8px;
    background: {p['input_bg']};
    color: {p['text']};
    selection-background-color: {p['accent']};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QDateEdit:focus, QTimeEdit:focus, QTextEdit:focus {{ border: 1px solid {p['accent']}; }}
QComboBox QAbstractItemView {{ background: {p['input_bg']}; color: {p['text']};
    selection-background-color: {p['select_bg']}; selection-color: {p['select_text']}; }}
/* 콤보 안의 입력칸 — 테두리를 또 그리면 이중선이 된다 */
QComboBox QLineEdit {{ border: none; background: transparent; padding: 0; }}
/* 검색형 드롭다운의 목록 (QCompleter 팝업 — 콤보의 자식이 아니라 별도 창이다) */
QListView#searchpopup {{
    background: {p['panel_bg']}; color: {p['text']};
    border: 1px solid {p['accent']}; border-radius: 8px;
    padding: 3px; outline: none;
}}
QListView#searchpopup::item {{ padding: 5px 8px; border-radius: 5px; }}
QListView#searchpopup::item:selected {{ background: {p['select_bg']}; color: {p['select_text']}; }}
QGroupBox {{
    border: 1px solid {p['border']};
    border-radius: 10px;
    margin-top: 10px;
    padding: 10px;
    background: {p['panel_bg']};
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 12px; padding: 0 5px;
    color: {p['subtext']}; font-weight: bold;
}}
QTabWidget::pane {{ border: 1px solid {p['border']}; border-radius: 9px; top: -1px; background: {p['panel_bg']}; }}
QTabBar::tab {{
    background: {p['tab_bg']};
    border: 1px solid {p['border']};
    border-top-left-radius: 9px; border-top-right-radius: 9px;
    padding: 7px 18px; margin-right: 3px; color: {p['subtext']};
}}
/* 고른 탭에 포인트색 띠를 얹는다 — 어느 탭에 있는지 글자색만으로는 약하다.
   테마마다 자기 accent 를 쓰므로 밝은 테마에서도 어색하지 않다.
   위쪽을 2px 로 키운 만큼 padding-top 을 1 줄여 글자가 안 밀리게 한다. */
QTabBar::tab:selected {{
    background: {p['panel_bg']}; color: {p['text']};
    border-bottom-color: {p['panel_bg']};
    border-top: 2px solid {p['accent']}; padding-top: 6px;
}}
/* ---- 왼쪽 메뉴(사이드바) + 오른쪽 카드 — v1.22 플로우 같은 배치 ---- */
QFrame#sidebar {{ background: {p['topbar']}; border: none; border-right: 1px solid {p['border']}; }}
QLabel#sidetitle {{ color: {p['topbar_text']}; font-size: 17px; font-weight: bold; }}
QLabel#sideaccount {{ color: {p['subtext']}; font-size: 12px; }}
QLabel#sidesync {{ color: {p['status_bad']}; font-size: 12px; }}
QLabel#sidecaption {{ color: {p['subtext']}; font-size: 11px; padding: 0 10px; }}
QFrame#sideline {{ background: {p['border']}; border: none; min-height: 1px; max-height: 1px; }}
QListWidget#navlist {{ background: transparent; border: none; outline: none; }}
QListWidget#navlist::item {{
    color: {p['topbar_text']}; padding: 0 10px; margin: 1px 0; border-radius: 10px;
}}
QListWidget#navlist::item:hover {{ background: {p['btn_hover']}; }}
QListWidget#navlist::item:selected {{ background: {p['select_bg']}; color: {p['nav_sel_text']}; }}
QPushButton#sidebtn {{
    background: transparent; border: none; border-radius: 10px;
    text-align: left; padding: 9px 10px 9px 13px; color: {p['topbar_text']};
}}
QPushButton#sidebtn:hover {{ background: {p['btn_hover']}; }}
QPushButton#sidebtn:pressed {{ background: {p['btn_pressed']}; }}
QPushButton#sideprimary {{
    background: {p['primary']}; color: {fill_text()}; border: none;
    border-radius: 10px; padding: 9px 12px;
}}
QPushButton#sideprimary:hover {{ background: {p['primary_hover']}; }}
QPushButton#sidesmall {{
    background: transparent; border: none; border-radius: 7px;
    padding: 4px 6px; color: {p['subtext']};
}}
QPushButton#sidesmall:hover {{ background: {p['btn_hover']}; color: {p['text']}; }}
QCheckBox#sidecheck {{ color: {p['subtext']}; font-size: 12px; }}
QWidget#pagearea {{ background: {p['window_bg']}; }}
QLabel#pagetitle {{ color: {p['text']}; font-size: 21px; font-weight: bold; }}
QLabel#pagedate {{ color: {p['subtext']}; }}
QTabWidget#pages::pane {{ border: none; top: 0px; background: transparent; }}
/* 화면 한 장 = 흰 카드 한 장. 대시보드는 카드 여러 장이라 바탕(window_bg) 위에 그대로 */
QWidget#pagecard {{
    background: {p['panel_bg']}; border: 1px solid {p['border']}; border-radius: 14px;
}}
QWidget#dashpage {{ background: transparent; }}
QFrame#card {{
    background: {p['panel_bg']}; border: 1px solid {p['border']}; border-radius: 14px;
}}
QLabel#cardtitle {{ color: {p['text']}; font-size: 15px; font-weight: bold; }}
QLabel#cardcount {{ color: {p['nav_sel_text']}; font-size: 12px; padding-left: 4px; }}
QTextBrowser#dashtext {{ border: none; background: transparent; padding: 0; }}
QPushButton#dashprimary {{
    background: {p['primary']}; color: {fill_text()}; border: none;
    border-radius: 8px; padding: 5px 14px;
}}
QPushButton#dashprimary:hover {{ background: {p['primary_hover']}; }}
QPushButton#cardbtn {{
    background: transparent; border: 1px solid {p['border']}; border-radius: 7px;
    padding: 2px 10px; color: {p['subtext']};
}}
QPushButton#cardbtn:hover {{ background: {p['btn_hover']}; color: {p['text']}; }}
QToolButton#dashtile {{
    background: transparent; border: none; border-radius: 12px;
    color: {p['text']}; font-size: 12px; padding: 4px;
}}
QToolButton#dashtile:hover {{ background: {p['btn_hover']}; }}
/* 표 줄에 마우스를 올리면 뜨는 작은 단추(내 할일 — v1.35) */
QToolButton#rowact {{
    background: {p['panel_bg']}; border: 1px solid {p['border']}; border-radius: 6px;
    padding: 1px 8px; color: {p['text']}; font-size: 12px;
}}
QToolButton#rowact:hover {{ background: {p['btn_hover']}; border-color: {p['accent']}; }}
/* 거르기 칩(고객 진행현황 · 자료 분류 — v1.35) */
QPushButton#chip {{
    background: {p['btn_bg']}; border: 1px solid {p['border']}; border-radius: 12px;
    padding: 3px 11px; color: {p['subtext']};
}}
QPushButton#chip:hover {{ background: {p['btn_hover']}; color: {p['text']}; }}
QPushButton#chip:checked {{
    background: {p['select_bg']}; color: {p['nav_sel_text']}; border-color: {p['accent']};
    font-weight: bold;
}}
/* 구글 연결 표시 — 잘 붙어 있으면 작은 점 하나(문제가 있을 때만 글자로) */
QLabel#gdot {{ color: {p['status_ok']}; font-size: 15px; padding: 0 2px; }}
QTableWidget {{
    border: 1px solid {p['border']};
    border-radius: 9px;
    background: {p['panel_bg']};
    gridline-color: {p['grid']};
    selection-background-color: {p['select_bg']};
    selection-color: {p['select_text']};
    alternate-background-color: {p['window_bg']};
}}
QHeaderView::section {{
    background: {p['header_bg']}; color: {p['subtext']};
    border: none; border-right: 1px solid {p['border']}; border-bottom: 1px solid {p['border']};
    padding: 6px;
}}
QCheckBox {{ spacing: 6px; }}
QLabel {{ background: transparent; }}
QListWidget {{
    background: {p['panel_bg']}; color: {p['text']};
    border: 1px solid {p['border']}; border-radius: 8px;
}}
QListWidget::item:selected {{ background: {p['select_bg']}; color: {p['select_text']}; }}
/* 좌우로 나눈 화면의 손잡이 — 규칙이 없으면 시스템 기본이 검은 선으로 그려진다 */
QSplitter {{ background: transparent; }}
QSplitter::handle {{ background: transparent; border: none; image: none; }}
QSplitter::handle:horizontal {{ width: 8px; }}
QSplitter::handle:vertical {{ height: 8px; }}
QDialog, QMessageBox {{ background: {p['window_bg']}; }}
/* 스크롤 영역 — 규칙이 없으면 윈도우 시스템(다크) 테마가 배경으로 새어 나온다 */
QScrollArea {{ background: {p['window_bg']}; border: none; }}
QScrollArea > QWidget > QWidget {{ background: {p['window_bg']}; }}
QScrollArea > QWidget#dlgbody {{ background: {p['window_bg']}; }}
QWidget#dlgbody {{ background: {p['window_bg']}; }}
QAbstractScrollArea::corner {{ background: {p['window_bg']}; }}
QScrollBar:vertical {{ border: none; background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p['scroll']}; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {p['scroll_hover']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ border: none; background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p['scroll']}; border-radius: 5px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QCalendarWidget QWidget {{ alternate-background-color: {p['window_bg']}; }}
QCalendarWidget QAbstractItemView:enabled {{
    background: {p['panel_bg']}; color: {p['text']};
    selection-background-color: {p['select_bg']}; selection-color: {p['select_text']};
}}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {p['header_bg']}; }}
/* 연/월 글씨는 기본(10pt)보다 한 단계 크게 — 달력에서 제일 먼저 보는 글자다 */
QCalendarWidget QToolButton {{ color: {p['text']}; background: transparent; border-radius: 6px;
    padding: 4px 10px; font-size: 12pt; }}
QCalendarWidget QToolButton:hover {{ background: {p['btn_hover']}; }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; }}
/* 연도를 눌러 고칠 때 뜨는 칸 — 위 글씨와 크기를 맞춘다 */
QCalendarWidget QSpinBox {{ background: {p['input_bg']}; color: {p['text']}; font-size: 12pt; }}
QCalendarWidget QMenu {{ background: {p['panel_bg']}; color: {p['text']}; }}
QMenu {{
    background: {p['panel_bg']}; color: {p['text']};
    border: 1px solid {p['border']}; border-radius: 8px; padding: 4px;
}}
QMenu::item {{ padding: 5px 22px; border-radius: 5px; color: {p['text']}; }}
QMenu::item:selected {{ background: {p['select_bg']}; color: {p['select_text']}; }}
QMenu::separator {{ height: 1px; background: {p['border']}; margin: 4px 8px; }}
"""
