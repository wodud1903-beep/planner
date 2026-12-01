"""v1.43 — 카톡 매크로 기본값(모든 PC 한 번) · 고객 목록 글자 크기 · 자료검색 고른 자료 제목."""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import json
import os
import tempfile

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SRC = _ROOT / "python" / "planner"

print("\n[1] 카톡 매크로 발송 간격 — 950 · 800 · 1400 · 1")
from planner import kakao_macro as km  # noqa: E402

ok("기본값", km.DEFAULTS == {"textsleep": 950, "nextsleep": 800, "imagesleep": 1400, "dupdays": 1})
ok("[기본값] 단추도 같은 값", km.DEFAULT_BUTTON == {"textsleep": 950, "nextsleep": 800, "imagesleep": 1400})
ok("폰 알림 켜짐", km.PRESET["notify"] == 1)
d = tempfile.mkdtemp()
# (가) 처음 쓰는 PC
p = km.Prefs(os.path.join(d, "a.json"))
ok("처음 PC — 맞춘다", p.apply_preset())
ok("값", (p.interval1, p.interval2, p.interval3, p.dupdays) == (950, 800, 1400, 1) and p.option("notify"))
ok("두 번째는 그대로", not p.apply_preset())
# (나) 예전 값을 쓰던 PC(A1Auto 값 · 옛날 시각)
path = os.path.join(d, "b.json")
_pl.Path(path).write_text(json.dumps({"settings": {"textsleep": 700, "nextsleep": 700, "imagesleep": 1200,
                                                   "dupdays": 3, "notify": 0,
                                                   "at": "2026-11-20T00:00:00.000000Z"}}), encoding="utf-8")
p = km.Prefs(path)
ok("예전 값 PC — 바꾼다", p.apply_preset()
   and (p.interval1, p.interval2, p.interval3, p.dupdays) == (950, 800, 1400, 1) and p.option("notify"))
ok("시각은 고정(PRESET_AT)", p.data["settings"]["at"] == km.PRESET_AT)
ok("파일에도", json.loads(_pl.Path(path).read_text(encoding="utf-8"))["settings"]["textsleep"] == 950)
# (다) 이 판 뒤에 고친 값은 그대로
p.set_intervals(1000, 900, 1500, 2)
ok("뒤에 고친 값은 건드리지 않는다", not p.apply_preset() and p.interval1 == 1000)
# (라) jy.ini 보다 먼저
ini = os.path.join(d, "jy.ini")
_pl.Path(ini).write_text("[JY]\ntextsleep=500\nnextsleep=500\nimagesleep=900\n", encoding="utf-8")
p = km.Prefs(os.path.join(d, "c.json"))
p.apply_preset()
ok("jy.ini 로 덮지 않는다", not p.seed_from_ini(ini) and p.interval1 == 950)
# (마) 계정과 맞추기 — 옛 계정 값보다 이기고, 나중에 고친 계정 값에는 진다
old_remote = {"settings": {"textsleep": 700, "nextsleep": 700, "imagesleep": 1200, "dupdays": 1,
                           "at": "2026-11-25T00:00:00.000000Z"}}
p = km.Prefs(os.path.join(d, "e.json"))
p.apply_preset()
out, push = km.merge(p.data, old_remote)
ok("옛 계정 값보다 이 값 · 계정에 올린다", out["settings"]["textsleep"] == 950 and push)
new_remote = {"settings": {"textsleep": 1100, "nextsleep": 800, "imagesleep": 1400, "dupdays": 1,
                           "at": "2026-12-01T00:00:00.000000Z"}}
out, _push = km.merge(p.data, new_remote)
ok("나중에 다른 PC 에서 고친 값이 이긴다", out["settings"]["textsleep"] == 1100)
ok("수정로그에 v1.43 절(새것이 위라 맨 위가 아닐 수 있다)",
   any(d == "2026-11-30" and "v1.43.0" in v for d, v, _l in km.CHANGE_LOG))
_view = (SRC / "kakao_macro_view.py").read_text(encoding="utf-8")
ok("매크로 화면이 켤 때 맞춘다(jy.ini 보다 먼저)",
   _view.index("self.prefs.apply_preset()") < _view.index("self.prefs.seed_from_ini()"))

print("\n[2] 고객 목록 글자 크기")
from planner.models import AppSettings  # noqa: E402

s = AppSettings()
ok("처음엔 10pt", s.cust_font == 10)
o = s.to_dict() if hasattr(s, "to_dict") else None
_mw = (SRC / "main_window.py").read_text(encoding="utf-8")
_md = (SRC / "models.py").read_text(encoding="utf-8")
ok("설정에 저장 · 읽기", '"custFont": int(self.cust_font or 10)' in _md
   and 's.cust_font = max(8, min(16, int(o.get("custFont", 10) or 10)))' in _md)
ok("[재계약] 바로 오른쪽에 가− · 가+",
   _mw.index('self.btn_view_renew.clicked.connect') < _mw.index('self.btn_cust_font_dn = QPushButton("가−")')
   < _mw.index('row.addStretch()\n        row.addWidget(QLabel("검색:"))'))
ok("표 글자 크기가 설정을 따른다", 'font-size: {self._cust_font()}pt;' in _mw)

from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication.instance() or QApplication([])
from planner import theme  # noqa: E402
from planner.main_window import MainWindow  # noqa: E402


class _W:
    CUST_WIDTHS = MainWindow.CUST_WIDTHS
    CUST_FONT_MIN, CUST_FONT_MAX, CUST_FONT_BASE = (MainWindow.CUST_FONT_MIN, MainWindow.CUST_FONT_MAX,
                                                    MainWindow.CUST_FONT_BASE)
    _cust_font = MainWindow._cust_font
    _cust_w = MainWindow._cust_w
    _cust_table_css = MainWindow._cust_table_css


w = _W()
w.settings = AppSettings()
ok("10pt 열 폭 그대로", [w._cust_w(i) for i in range(10)] == list(MainWindow.CUST_WIDTHS))
w.settings.cust_font = 13
ok("13pt 면 열도 1.3배", w._cust_w(1) == round(236 * 1.3) and "font-size: 13pt" in w._cust_table_css())
w.settings.cust_font = 99
ok("16pt 를 넘지 않는다", w._cust_font() == 16)
w.settings.cust_font = 0
ok("이상한 값은 10pt", w._cust_font() == 10)

print("\n[3] 자료검색 — 고른 자료의 제목")
from PySide6.QtCore import QModelIndex, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem  # noqa: E402
from planner import kb_tab  # noqa: E402

for t in ("light", "dark", "warm") if "warm" in theme.THEMES else ("light", "dark"):
    theme.set_theme(t)
    theme.apply_to_app(app)
    lst = QListWidget()
    lst.setStyleSheet("QListWidget { font-size: 12pt; } QListWidget::item { padding: 6px 4px; }")
    li = QListWidgetItem("x")
    li.setData(Qt.UserRole, {"title": "개인 심사서류", "category": "심사서류"})
    lst.addItem(li)
    lst.resize(400, 120)
    lst.show()
    app.processEvents()
    dg = kb_tab._ItemDelegate(lst)
    opt = QStyleOptionViewItem()
    opt.initFrom(lst)
    opt.rect = QRect(0, 0, 400, 60)
    opt.state |= QStyle.State_Selected
    opt.widget = lst
    # 윈도에서처럼 '선택 글자색' 이 흰색으로 오는 경우를 흉내 낸다(실제 PC 에서 제목이 안 보였던 까닭)
    from PySide6.QtGui import QPalette  # noqa: E402
    opt.palette.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    img = QImage(400, 60, QImage.Format_ARGB32)
    img.fill(QColor(theme.c("select_bg")))
    pa = QPainter(img)
    dg.paint(pa, opt, lst.model().index(0, 0))
    pa.end()
    # 제목 줄에서 바탕과 가장 다른 점 — 글자가 보이면 select_text 에 가깝다
    bg = QColor(theme.c("select_bg"))
    want = QColor(theme.c("select_text"))
    best = 0
    for x in range(8, 300):
        for y in range(6, 28):
            c = img.pixelColor(x, y)
            dist = abs(c.red() - bg.red()) + abs(c.green() - bg.green()) + abs(c.blue() - bg.blue())
            best = max(best, dist)
    ok(f"{t}: 고른 줄에도 제목이 보인다(바탕과 색 차 {best})", best > 200)
    lst.close()
_kb = (SRC / "kb_tab.py").read_text(encoding="utf-8")
ok("선택 글자색은 테마에서", 'hi = QColor(theme.c("select_text"))' in _kb)

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
