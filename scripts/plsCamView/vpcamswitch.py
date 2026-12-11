# -*- coding: utf-8 -*-
u"""
vpcamswitch — Maya 標準のビューポートに、カメラの切替を出す
=============================================================
各 modelPanel のパネルメニュー(View / Shading / Lighting ...)の行の中央に
    [‹] [📷 カメラ名 ▾] [›] [TSBB]
を置く。パネルの高さは増やさない。アイコンの列とも重ならない。

[TSBB] は、TSBB(TimeSliderBookmarkBar)のカメラ指定に対応した版が入っている時だけ出るスイッチ(API 2)。
    入: ブックマークにカメラの指定があるフレームでは、そのカメラへ切り替える。指定が無いフレームは、カメラ欄で選んだカメラ。
    切: いつも、カメラ欄で選んだカメラ。
  TSBB との受け渡しは、ツール側が install(..., tsbb=<自分の tsbbcam モジュール>) で渡した物を使う(このファイルは、ツールの中のモジュールを読み込まない)。
  入り切りは、Maya を閉じるまでの間だけ覚える(ビューごと)。TSBB が無い環境では、何も出さず、エラーも出さない。

**このファイルは plsCamView と plsFxView の両方に、同じ中身で入る。**
2 つのツールが同時に入っていても、切替は 1 つのビューに 1 つだけ出る:

    ・動かす本体(_Manager)は Maya 1 つにつき 1 つ。sys.modules の共通の置き場(REGISTRY_KEY)に控える
    ・後から来たツールは、同じか新しい版が動いていれば何もしない。古い版が動いていれば、止めてから自分の版で動かす
    ・入り切りは 2 つのツールで共通の optionVar(OPTVAR)1 つ
    ・ツール自身のウィンドウの中のビュー(自前のカメラバーがある)には出さない

使い方(ツール側):
    (自分のパッケージから vpcamswitch を読み込んで)
    vpcamswitch.install("plsFxView", panel_filter=lambda: set(自分のビューの modelPanel 名))
    vpcamswitch.uninstall("plsFxView")       # ツールを外す時
    vpcamswitch.set_enabled(True / False)    # 設定のチェックボックスから
"""
from __future__ import absolute_import

import gc
import sys
import time as _time
import types

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance, isValid
except Exception:                                   # Maya 2024 以前
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance, isValid

try:
    from maya import cmds
    import maya.OpenMayaUI as omui
except Exception:                                   # Maya の外(試験)
    cmds = None
    omui = None

API_VERSION = 2                                     # 中身を変えたら上げる(新しい方が動く)。2 = TSBB のスイッチ
REGISTRY_KEY = "_pls_vpcamswitch_registry"
MANAGER_NAME = "plsVpCamSwitchManager"
WIDGET_NAME = "plsVpCamSwitch"
OPTVAR = "plsVpCamSwitchEnabled"
OWN_PREFIXES = ("plsFxView", "plsCamView")          # ツール自身のウィンドウ(この中のビューには出さない)
TICK_MS = 500
MENU_BAR_SEARCH_DEPTH = 6                           # パネルの部品から外側へ、メニューの行を探す段数


# ==========================================================================
#  共通の置き場(2 つのツールで 1 つ)
# ==========================================================================
def _registry():
    reg = sys.modules.get(REGISTRY_KEY)
    if reg is None:
        reg = types.ModuleType(REGISTRY_KEY)
        reg.owners = set()          # 使っているツールの名前
        reg.panel_filters = {}      # ツール名 -> 自分のビューの modelPanel 名を返す関数
        reg.manager = None          # 動いている本体
        reg.api = 0                 # 動いている本体の版
        sys.modules[REGISTRY_KEY] = reg
    # API 2 で足した置き場(API 1 の版が先に作った置き場にも足す)
    if not hasattr(reg, "tsbb"):
        reg.tsbb = None             # TSBB との受け渡し(ツールの tsbbcam モジュール。無ければ None)
    if not hasattr(reg, "tsbb_state"):
        reg.tsbb_state = {}         # modelPanel 名 -> {"base": 選んでいるカメラ, "applied": 最後に合わせたカメラ}。ある = スイッチが入
    return reg


TSBB_CHECK_SECONDS = 5.0     # TSBB が入っているかを調べ直す間隔(0.5 秒ごとの見回りのたびには調べない)
_tsbb_seen = {"at": -1.0e9, "on": False}


def _tsbb():
    u"""TSBB との受け渡し(ツールが渡した tsbbcam)。無ければ None。"""
    return getattr(_registry(), "tsbb", None)


def tsbb_available():
    u"""[TSBB] のスイッチを出すか。受け渡しが無い・TSBB が無い・古い時は False(例外は出さない)。"""
    t = _tsbb()
    if t is None:
        return False
    now = _time.time()
    if 0.0 <= now - _tsbb_seen["at"] < TSBB_CHECK_SECONDS:
        return _tsbb_seen["on"]
    try:
        on = bool(t.available())
    except Exception:
        on = False
    _tsbb_seen["at"] = now
    _tsbb_seen["on"] = on
    return on


def tsbb_states():
    return _registry().tsbb_state


def _alive(obj):
    try:
        return obj is not None and isValid(obj)
    except Exception:
        return False


def is_enabled():
    u"""入り切り(2 つのツールで共通)。設定が無ければ入。"""
    if cmds is None:
        return False
    try:
        if not cmds.optionVar(exists=OPTVAR):
            return True
        return bool(cmds.optionVar(q=OPTVAR))
    except Exception:
        return True


def set_enabled(on):
    if cmds is None:
        return False
    cmds.optionVar(iv=(OPTVAR, 1 if on else 0))
    out = apply()
    _notify(bool(on))
    return out


def _listeners():
    reg = _registry()
    got = getattr(reg, "listeners", None)
    if got is None:
        got = reg.listeners = {}
    return got


def add_listener(owner, fn):
    u"""入り切りが変わったら fn(on) を呼ぶ(ツールの設定画面のスイッチを合わせるため)。ツール名 1 つにつき 1 つ。"""
    _listeners()[str(owner)] = fn


def remove_listener(owner):
    _listeners().pop(str(owner), None)


def _notify(on):
    for owner, fn in list(_listeners().items()):
        try:
            fn(on)
        except Exception as e:                      # 相手のツールの画面が壊れていても、こちらは止めない
            _log(u"listener {}: {}".format(owner, e), once="listener:" + owner)


def owners():
    return sorted(_registry().owners)


def is_running():
    return _alive(_registry().manager)


def install(owner, panel_filter=None, tsbb=None):
    u"""ツールが「使う」と名乗る。もう動いていれば何もしない(古い版が動いていれば入れ替える)。
    tsbb = ツールの tsbbcam モジュール(available / usable / register / clear_cache / camera_at / Watcher を持つ物)。渡すと [TSBB] のスイッチが使える。"""
    reg = _registry()
    reg.owners.add(str(owner))
    if panel_filter is not None:
        reg.panel_filters[str(owner)] = panel_filter
    if tsbb is not None:
        reg.tsbb = tsbb
        _tsbb_seen["at"] = -1.0e9
    return apply()


def uninstall(owner):
    u"""ツールが「使わない」と名乗る。使うツールが 1 つも無くなったら止める。"""
    reg = _registry()
    reg.owners.discard(str(owner))
    reg.panel_filters.pop(str(owner), None)
    remove_listener(owner)
    return apply()


def apply():
    u"""今の状態(使うツール・入り切り)に合わせて、本体を動かす / 止める。動いていれば True。"""
    reg = _registry()
    mgr = reg.manager
    alive = _alive(mgr)
    want = bool(reg.owners) and is_enabled() and cmds is not None
    if want:
        try:
            want = not cmds.about(batch=True)
        except Exception:
            pass
    if not want:
        if alive:
            _stop(mgr)
        reg.manager = None
        reg.api = 0
        reg.tsbb_state.clear()      # 切替を出さないなら、TSBB のスイッチも切(ビューのカメラは、その時のまま)
        return False
    if alive and reg.api >= API_VERSION:
        try:
            mgr.refresh_now()
        except Exception:
            pass
        return True
    if alive:
        _stop(mgr)                  # 古い版 → 止めてから、この版で動かす
    reg.manager = _Manager(_main_window())
    reg.api = API_VERSION
    return True


def _stop(mgr):
    try:
        mgr.shutdown()
    except Exception as e:
        _log(u"stop: {}".format(e))


_logged = set()


def _log(msg, once=None):
    if once is not None:
        if once in _logged:
            return
        _logged.add(once)
    try:
        print(u"[plsVpCamSwitch] {}".format(msg))
    except Exception:
        pass


# ==========================================================================
#  Maya の側
# ==========================================================================
def _text(ja, en):
    u"""Maya の表示言語が日本語なら日本語、ほかは英語。"""
    try:
        if (cmds.about(uiLanguage=True) or u"").lower().startswith("ja"):
            return ja
    except Exception:
        pass
    return en


def _main_window():
    try:
        ptr = omui.MQtUtil.mainWindow()
        if ptr:
            return wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        pass
    return None


def list_cameras():
    u"""シーンのカメラ(transform 名)。透視 → 正射影の順(ツールのカメラ一覧と同じ並び)。"""
    try:
        cams = cmds.listCameras(perspective=True) or []
        cams += cmds.listCameras(orthographic=True) or []
    except Exception:
        cams = []
    out = []
    for c in cams:
        if c not in out:
            out.append(c)
    return out


def _long(name):
    try:
        found = cmds.ls(name, long=True) or []
        return found[0] if found else name
    except Exception:
        return name


def panel_camera(panel):
    u"""そのビューが今見ているカメラ(transform の長い名前)。取れなければ空。"""
    try:
        cam = cmds.modelPanel(panel, q=True, camera=True) or u""
        if not cam:
            return u""
        if cmds.nodeType(cam) == "camera":
            parent = cmds.listRelatives(cam, parent=True, fullPath=True) or []
            return parent[0] if parent else _long(cam)
        return _long(cam)
    except Exception:
        return u""


def visible_model_panels():
    try:
        vis = cmds.getPanel(visiblePanels=True) or []
        return [p for p in vis if cmds.getPanel(typeOf=p) == "modelPanel"]
    except Exception:
        return []


def menu_bar_of(panel):
    u"""modelPanel のパネルメニューの行(QMenuBar)。見つからない・隠してある時は None。"""
    try:
        ptr = omui.MQtUtil.findControl(panel)
        if not ptr:
            return None
        w = wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        return None
    # 探す途中で作った親の控え(Python 側の包み)は、見つけた行に持たせて生かしておく。
    # 親の控えが先に消えると、PySide がその子(= ここで返す行)の控えも「消えた物」にしてしまい、
    # 返した直後に "Internal C++ object already deleted" になる(切り離したビューで起きた。Maya の作法どおりの対処)
    keep = [w]
    q = w
    for depth in range(MENU_BAR_SEARCH_DEPTH):
        # Maya の版や置き方で、返る階層が内側の事がある(切り離したビュー = Tear Off Copy は 3 つ外側に行がある)。
        # 外側へ広げるほど隣のビューの行を拾いかねないので、2 つより外では「行の名前 = パネルの名前」の物だけを取る
        if q is None:
            break
        try:
            for bar in q.findChildren(QtWidgets.QMenuBar):
                # 消えた行の控え(同じ番地に新しい行ができた時に、古い控えが返る事がある)は使わない。次の回に取り直す
                if not _alive(bar):
                    continue
                if bar.objectName() == panel or (depth < 3 and bar.parentWidget() is q):
                    try:
                        bar._pls_keep = tuple(keep)
                    except Exception:
                        pass
                    return bar
            q = q.parentWidget()
            keep.append(q)
        except Exception:
            return None
    return None


def in_own_window(widget):
    u"""ツール自身のウィンドウの中か(名前が plsFxView / plsCamView で始まる親がいる)。"""
    q = widget
    while q is not None:
        name = q.objectName() or u""
        if name.startswith(OWN_PREFIXES):
            return True
        q = q.parentWidget()
    return False


# ==========================================================================
#  置き方(Maya の外でも試せる計算だけの関数)
# ==========================================================================
def layout_switch(bar_width, menus_right, want_combo, arrow, gap, min_combo, margin, fixed=0):
    u"""メニューの行の中での置き方を決める。
    fixed       … 欄の右にいつも置く物の幅(間を含む。[TSBB] のスイッチ。無ければ 0)
    bar_width   … 行の幅
    menus_right … 一番右のメニューの右端(ここより左には置かない)
    want_combo  … カメラ名の欄の望ましい幅 / min_combo … これより狭くなるなら出さない
    arrow       … ‹ › 1 個の幅 / gap … 部品の間 / margin … メニューとの間・右端との間
    戻り値 (x, combo_width, show_arrows)。出せない時は None。
    中央に置けるなら中央。メニューに当たるなら右へ寄せる。入り切らなければ欄を縮める → 矢印を外す → 出さない。"""
    left = int(menus_right + margin)
    right = int(bar_width - margin)
    room = right - left
    if room <= 0:
        return None
    arrows = 2 * (arrow + gap)
    for show_arrows in (True, False):
        extra = (arrows if show_arrows else 0) + int(fixed)
        combo = min(int(want_combo), room - extra)
        if combo < int(min_combo):
            continue
        total = combo + extra
        x = int(round((bar_width - total) / 2.0))
        if x < left:
            x = left
        if x + total > right:
            x = right - total
        return (x, combo, show_arrows)
    return None


# ==========================================================================
#  部品
# ==========================================================================
def _qc(r, g, b, a=1.0):
    c = QtGui.QColor(r, g, b)
    c.setAlphaF(a)
    return c


_TEXT_HI = (238, 242, 248)
_TEXT = (196, 204, 216)


class _Arrow(QtWidgets.QAbstractButton):
    u"""‹ / › の丸いボタン。"""

    def __init__(self, direction, parent=None):
        super(_Arrow, self).__init__(parent)
        self._dir = -1 if direction < 0 else 1
        self._hover = False
        self.setFocusPolicy(QtCore.Qt.NoFocus)      # ビューのホットキーを奪わない
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super(_Arrow, self).enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super(_Arrow, self).leaveEvent(e)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on = self.isEnabled()
        hot = self._hover and on
        p.setPen(QtGui.QPen(_qc(186, 215, 247, 0.30 if hot else 0.18), 1.0))
        p.setBrush(_qc(186, 214, 247, 0.20 if self.isDown() else (0.16 if hot else 0.10)))
        p.drawEllipse(r)
        s = min(self.width(), self.height())
        w, h = s * 0.16, s * 0.34
        cx = self.width() / 2.0 - self._dir * s * 0.02
        cy = self.height() / 2.0
        path = QtGui.QPainterPath()
        path.moveTo(cx - self._dir * w / 2.0, cy - h / 2.0)
        path.lineTo(cx + self._dir * w / 2.0, cy)
        path.lineTo(cx - self._dir * w / 2.0, cy + h / 2.0)
        pen = QtGui.QPen(_qc(*(_TEXT_HI if on else _TEXT), a=1.0 if on else 0.35), max(1.2, s * 0.085))
        pen.setCapStyle(QtCore.Qt.RoundCap)
        pen.setJoinStyle(QtCore.Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawPath(path)
        p.end()


class _Toggle(QtWidgets.QAbstractButton):
    u"""[TSBB] の入り切り。入の時は色が付く。"""

    def __init__(self, text, parent=None):
        super(_Toggle, self).__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self._hover = False
        self.setFocusPolicy(QtCore.Qt.NoFocus)      # ビューのホットキーを奪わない
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super(_Toggle, self).enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super(_Toggle, self).leaveEvent(e)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        H = float(self.height())
        k = H / 20.0
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on = self.isChecked()
        if on:
            p.setPen(QtGui.QPen(_qc(186, 215, 247, 0.45), 1.0))
            p.setBrush(_qc(122, 86, 245, 1.0) if self._hover else _qc(102, 58, 243, 1.0))      # ツールの「入」の色(#663af3 / #7a56f5)
        else:
            p.setPen(QtGui.QPen(_qc(186, 215, 247, 0.30 if self._hover else 0.18), 1.0))
            p.setBrush(_qc(186, 214, 247, 0.16 if self._hover else 0.06))
        p.drawRoundedRect(r, H / 2.0, H / 2.0)
        f = QtGui.QFont(self.font())
        f.setPixelSize(max(8, int(round(10.5 * k))))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QtGui.QColor(255, 255, 255) if on else _qc(*_TEXT, a=1.0 if self._hover else 0.75))
        p.drawText(QtCore.QRectF(self.rect()), QtCore.Qt.AlignCenter, self.text())
        p.end()


class _Combo(QtWidgets.QComboBox):
    u"""[📷] カメラ名(中央) [▾]。自前で描く。"""

    tsbb_cam = None         # [TSBB] が入で、ブックマークのカメラで見ている間、そのカメラ(表示は「TSBB · カメラ名」)

    def __init__(self, parent=None):
        super(_Combo, self).__init__(parent)
        self._hover = False
        self.setFocusPolicy(QtCore.Qt.NoFocus)      # ビューのホットキーを奪わない
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumWidth(0)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super(_Combo, self).enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super(_Combo, self).leaveEvent(e)

    def wheelEvent(self, e):
        # ホイールで前後のカメラへ(端で折り返さない。行き過ぎを防ぐ)
        try:
            delta = e.angleDelta().y()
        except Exception:
            delta = 0
        if delta and self.count() > 1:
            i = self.currentIndex() + (-1 if delta > 0 else 1)
            if 0 <= i < self.count():
                self.setCurrentIndex(i)
                self.activated.emit(i)
        e.accept()

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        H = float(self.height())
        k = H / 20.0
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QtGui.QPen(_qc(186, 215, 247, 0.30 if self._hover else 0.18), 1.0))
        p.setBrush(_qc(186, 214, 247, 0.16 if self._hover else 0.10))
        p.drawRoundedRect(r, H / 2.0, H / 2.0)
        hi = QtGui.QColor(*_TEXT_HI)
        # カメラのアイコン(左): 本体 + ファインダー + レンズ
        iw, ih = 13.0 * k, 9.0 * k
        ix, iy = 9.0 * k, (H - ih) / 2.0 + 0.5 * k
        body = QtGui.QPainterPath()
        body.addRoundedRect(QtCore.QRectF(ix, iy, iw, ih), 1.8 * k, 1.8 * k)
        body.addRoundedRect(QtCore.QRectF(ix + iw * 0.30, iy - 2.0 * k, iw * 0.40, 2.6 * k), 0.8 * k, 0.8 * k)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(hi)
        p.drawPath(body.simplified())
        p.setBrush(_qc(40, 46, 56, 1.0))
        p.drawEllipse(QtCore.QPointF(ix + iw / 2.0, iy + ih / 2.0), 2.6 * k, 2.6 * k)
        # 名前(中央)
        name = (self.currentText() or u"").split("|")[-1] or u"—"
        if self.tsbb_cam:
            name = u"TSBB \u00b7 " + self.tsbb_cam.split("|")[-1]
        left, rightpad = 27.0 * k, 22.0 * k
        text_rect = QtCore.QRectF(left, 0, max(0.0, self.width() - left - rightpad), H)
        f = QtGui.QFont(self.font())
        f.setPixelSize(max(9, int(round(12.0 * k))))
        f.setBold(True)
        p.setFont(f)
        p.setPen(hi if self.isEnabled() else _qc(*_TEXT, a=0.5))
        fm = QtGui.QFontMetrics(f)
        p.drawText(text_rect, QtCore.Qt.AlignCenter, fm.elidedText(name, QtCore.Qt.ElideMiddle, int(text_rect.width())))
        # ▾(右)
        w, h = 8.0 * k, 4.5 * k
        cx, cy = self.width() - 13.0 * k, H / 2.0 + 0.5
        tri = QtGui.QPainterPath()
        tri.moveTo(cx - w / 2.0, cy - h / 2.0)
        tri.lineTo(cx + w / 2.0, cy - h / 2.0)
        tri.lineTo(cx, cy + h / 2.0)
        tri.closeSubpath()
        p.fillPath(tri, QtGui.QColor(*_TEXT))
        p.end()


class _Switch(QtWidgets.QWidget):
    u"""1 つのビューの [‹] [カメラ名 ▾] [›] [TSBB]。メニューの行(QMenuBar)の子として置く。"""

    def __init__(self, bar, panel):
        super(_Switch, self).__init__(bar)
        self.setObjectName(WIDGET_NAME)
        self.bar = bar
        self.panel = panel
        self._names = None
        self._prev = _Arrow(-1, self)
        self._combo = _Combo(self)
        self._next = _Arrow(+1, self)
        self._tsbb = _Toggle(u"TSBB", self)
        self._tsbb.setVisible(False)
        self._tsbbShown = False
        self._prev.clicked.connect(self._on_prev)      # lambda で自分をつかまない(消えた後に控えが残らないように)
        self._next.clicked.connect(self._on_next)
        self._combo.activated.connect(self._on_activated)
        self._tsbb.clicked.connect(self._on_tsbb_clicked)
        self._prev.setToolTip(_text(u"前のカメラ", u"Previous camera"))
        self._next.setToolTip(_text(u"次のカメラ", u"Next camera"))
        self._tsbb.setToolTip(_text(u"入: TSBB のブックマークにカメラの指定があるフレームでは、そのカメラへ切り替える（指定が無いフレームは、カメラ欄で選んだカメラ）",
                                    u"On: frames inside a TSBB bookmark that has a camera use that camera (other frames use the camera picked here)"))
        bar.installEventFilter(self)
        self.place()
        self.show()

    def alive(self):
        return _alive(self) and _alive(self.bar)

    def dispose(self):
        try:
            if _alive(self.bar):
                self.bar.removeEventFilter(self)
        except Exception:
            pass
        try:
            if _alive(self):
                self.hide()
                self.setObjectName(u"")
                self.deleteLater()
        except Exception:
            pass

    def contextMenuEvent(self, event):
        # 右クリック: この切替を出さない(2 つのツールで共通の設定を切にする)
        try:
            menu = QtWidgets.QMenu(self)
            tools = u" / ".join(owners()) or u"plsCamView"      # 入っているツールの名前だけを出す
            act = menu.addAction(_text(u"Maya のビューにカメラ切替を出さない({} の設定で戻せます)".format(tools),
                                       u"Hide the camera switch in Maya viewports (turn it back on in {} settings)".format(tools)))
            got = menu.exec_(event.globalPos()) if hasattr(menu, "exec_") else menu.exec(event.globalPos())
            if got is act:
                QtCore.QTimer.singleShot(0, lambda: set_enabled(False))     # 自分を消すので、イベントを抜けてから
        except Exception as e:
            _log(u"menu: {}".format(e))

    def eventFilter(self, obj, event):
        try:
            if obj is self.bar and event.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Show, QtCore.QEvent.LayoutRequest):
                QtCore.QTimer.singleShot(0, self._place_safe)
        except Exception:
            pass
        return False

    def _place_safe(self):
        if self.alive():
            self.place()

    def place(self):
        bar = self.bar
        H = bar.height()
        k = max(0.5, H / 21.0)                      # 100% の時のメニューの行の高さ = 約 21
        h = max(12, int(round(H - 5 * k)))
        menus_right = 0
        for a in bar.actions():
            if a.isVisible():
                menus_right = max(menus_right, bar.actionGeometry(a).right())
        gap = int(round(4 * k))
        tsbb_w = int(round(46 * k)) if self._tsbbShown else 0
        got = layout_switch(bar.width(), menus_right, int(190 * k), h, gap, int(80 * k), int(round(12 * k)),
                            fixed=(tsbb_w + gap) if tsbb_w else 0)
        if got is None:
            self.setVisible(False)
            return
        x, combo_w, arrows = got
        self._prev.setVisible(arrows)
        self._next.setVisible(arrows)
        cx = 0
        if arrows:
            self._prev.setGeometry(0, 0, h, h)
            cx = h + gap
        self._combo.setGeometry(cx, 0, combo_w, h)
        total = cx + combo_w
        if arrows:
            self._next.setGeometry(total + gap, 0, h, h)
            total += gap + h
        self._tsbb.setVisible(bool(tsbb_w))
        if tsbb_w:
            self._tsbb.setGeometry(total + gap, 0, tsbb_w, h)
            total += gap + tsbb_w
        self.setGeometry(x, int((H - h) / 2), total, h)
        self.setVisible(True)
        self.raise_()

    # ---- 中身 -------------------------------------------------------------
    def sync(self, cams, current, tsbb=False, state=None):
        u"""cams = カメラの一覧(transform 名)、current = このビューのカメラ(長い名前)。
        tsbb = [TSBB] のスイッチを出すか。state = スイッチが入の時の控え({"base": 選んでいるカメラ, ...})。切なら None。
        入の間、欄に出すのは「選んでいるカメラ」。ビューがブックマークのカメラで見ている間は、表示に「TSBB · カメラ名」を出す。"""
        on = bool(tsbb) and state is not None
        if bool(tsbb) != self._tsbbShown:
            self._tsbbShown = bool(tsbb)
            self.place()
        if self._tsbb.isChecked() != on:
            self._tsbb.setChecked(on)
        over = None
        if on:
            base = state.get("base") or current
            if current and base and current != base:
                over = current
            current = base
        if over != self._combo.tsbb_cam:
            self._combo.tsbb_cam = over
            self._combo.update()
        longs = [_long(c) for c in cams]
        if current and current not in longs:
            cams = list(cams) + [current.split("|")[-1]]
            longs.append(current)
        if longs != self._names:
            self._names = longs
            self._combo.blockSignals(True)
            self._combo.clear()
            for short, full in zip(cams, longs):
                self._combo.addItem(short.split("|")[-1], full)
            self._combo.blockSignals(False)
        i = longs.index(current) if current in longs else -1
        if i != self._combo.currentIndex():
            self._combo.blockSignals(True)
            self._combo.setCurrentIndex(i)
            self._combo.blockSignals(False)
            self._combo.update()
        many = len(longs) > 1
        self._prev.setEnabled(many)
        self._next.setEnabled(many)
        self._combo.setToolTip(current or u"")

    def _on_prev(self, *_):
        self._step(-1)

    def _on_next(self, *_):
        self._step(+1)

    def _step(self, delta):
        n = self._combo.count()
        if n <= 1:
            return
        i = (max(0, self._combo.currentIndex()) + delta) % n
        self._combo.setCurrentIndex(i)
        self._on_activated(i)

    def _on_activated(self, index):
        cam = self._combo.itemData(index)
        if not cam:
            return
        try:
            if cmds.objExists(cam):
                st = tsbb_states().get(self.panel)
                if st is not None:
                    # [TSBB] が入: 選んだのは「選んでいるカメラ」(指定が無いフレームで使う物)。今のフレームに指定があれば、ビューはそのカメラのまま
                    st["base"] = _long(cam)
                    tsbb_apply(self.panel)
                else:
                    cmds.lookThru(self.panel, cam)
                cmds.setFocus(self.panel)           # キー操作をビューへ戻す
        except Exception as e:
            _log(u"lookThru {} -> {}: {}".format(self.panel, cam, e))

    def _on_tsbb_clicked(self, *_):
        try:
            tsbb_set(self.panel, self._tsbb.isChecked())
        except Exception as e:
            _log(u"tsbb {}: {}".format(self.panel, e))
        try:
            mgr = _registry().manager
            if _alive(mgr):
                mgr.refresh_now()
            cmds.setFocus(self.panel)
        except Exception:
            pass


# ==========================================================================
#  TSBB(ブックマークごとのカメラ指定)
# ==========================================================================
def _set_panel_camera(panel, cam):
    try:
        cmds.modelPanel(panel, e=True, camera=cam)
        return True
    except Exception:
        pass
    try:
        cmds.lookThru(panel, cam)
        return True
    except Exception:
        return False


def tsbb_apply(panel, cam=False):
    u"""[TSBB] が入のビューを、今のフレームのカメラへ合わせる。cam = そのフレームのブックマークのカメラ(False = ここで調べる。None = 指定なし)。
    指定があり、そのカメラが存在する間はそのカメラ。それ以外は、選んでいるカメラ。ビューのカメラを替えたら True(例外は出さない)。"""
    try:
        st = tsbb_states().get(panel)
        t = _tsbb()
        if st is None or t is None or cmds is None:
            return False
        if cam is False:
            cam = t.camera_at()
        use = cam if (cam and cmds.objExists(cam)) else None
        target = use or st.get("base")
        if not target or not cmds.objExists(target):
            return False
        target = _long(target)
        if cmds.nodeType(target) == "camera":
            par = cmds.listRelatives(target, parent=True, fullPath=True) or []
            target = par[0] if par else target
        if target == panel_camera(panel):
            st["applied"] = target
            return False
        if not _set_panel_camera(panel, target):
            return False
        st["applied"] = target
        return True
    except Exception:
        return False


def tsbb_set(panel, on):
    u"""そのビューの [TSBB] を入り切りする。使えない TSBB(古い版など)だった時は、警告を 1 行出して切のまま。入にできたら True。"""
    states = tsbb_states()
    t = _tsbb()
    if on:
        ok = False
        try:
            ok = t is not None and bool(t.usable())
        except Exception:
            ok = False
        if not ok:
            states.pop(panel, None)
            _tsbb_seen["at"] = -1.0e9       # 使えないと分かった: 次の見回りで調べ直す(スイッチを外す)
            try:
                cmds.warning(_text(u"[plsVpCamSwitch] この TSBB はカメラ指定に対応していません(TSBB v1.0.2 以上が必要)",
                                   u"[plsVpCamSwitch] This TSBB does not support per-bookmark cameras (TSBB v1.0.2 or later is required)"))
            except Exception:
                pass
            return False
        try:
            t.register()
            t.clear_cache()
        except Exception:
            pass
        states[panel] = {"base": panel_camera(panel), "applied": None}
        tsbb_apply(panel)
    else:
        st = states.pop(panel, None)
        try:
            base = st.get("base") if st else None
            if base and cmds.objExists(base) and _long(base) != panel_camera(panel):
                _set_panel_camera(panel, base)      # 切: 選んでいるカメラへ戻す
        except Exception:
            pass
    try:
        mgr = _registry().manager
        if _alive(mgr):
            mgr.tsbb_changed()
    except Exception:
        pass
    return bool(on)


class _Manager(QtCore.QObject):
    u"""動かす本体。Maya 1 つにつき 1 つ(_registry().manager)。"""

    def __init__(self, parent=None):
        super(_Manager, self).__init__(parent)
        self.setObjectName(MANAGER_NAME)
        self.api_version = API_VERSION
        self._items = {}                # modelPanel 名 -> _Switch
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._watch = None              # [TSBB] が入のビューがある間だけ、時間の変化を見張る(ツールの tsbbcam.Watcher)
        QtCore.QTimer.singleShot(0, self._tick)
        QtCore.QTimer.singleShot(0, self.tsbb_changed)     # 古い版から入れ替わった時: 入のビューが残っていれば、見張りを続ける

    # ---- TSBB ----
    def tsbb_changed(self):
        u"""[TSBB] が入のビューが増えた・減った。1 つでもあれば時間の見張りを始め、無ければ外す(例外は出さない)。"""
        try:
            t = _tsbb()
            if tsbb_states() and t is not None:
                if self._watch is None:
                    self._watch = t.Watcher()
                self._watch.start(self._on_tsbb_time)
            elif self._watch is not None:
                self._watch.stop()
                self._watch = None
        except Exception as e:
            _log(u"tsbb watch: {}".format(e), once="tsbbwatch")

    def _on_tsbb_time(self, frame=None):
        try:
            states = tsbb_states()
            t = _tsbb()
            if not states or t is None:
                return
            cam = t.camera_at(frame)        # 指定が無いフレームは None
            for panel in list(states.keys()):
                tsbb_apply(panel, cam)
        except Exception:
            pass

    def shutdown(self):
        try:
            self._timer.stop()
        except Exception:
            pass
        try:
            if self._watch is not None:
                self._watch.stop()
                self._watch = None
        except Exception:
            pass
        for sw in list(self._items.values()):
            sw.dispose()
        self._items.clear()
        try:
            self.setObjectName(u"")
            self.deleteLater()
        except Exception:
            pass

    def refresh_now(self):
        self._tick()

    def panels(self):
        return sorted(self._items.keys())

    def _tick(self):
        try:
            self._sync()
        except Exception as e:
            _log(u"sync: {}".format(e), once=str(e)[:80])

    def _excluded(self):
        out = set()
        for fn in list(_registry().panel_filters.values()):
            try:
                out.update(fn() or ())
            except Exception:
                pass
        return out

    def _sync(self):
        if cmds is None:
            return
        # 先に、消えた行に付いていた切替の控えを捨てる。控えを持ったままだと、同じ番地にできた新しい行を
        # 「消えた物」として受け取ってしまう(Maya がパネルを作り直した後)
        purged = False
        for panel in list(self._items.keys()):
            if not self._items[panel].alive():
                self._items.pop(panel).dispose()
                purged = True
        if purged:
            gc.collect()
        cams = list_cameras()
        excluded = self._excluded()
        seen = set()
        # [TSBB]: 出すか(TSBB が無い・古いなら出さない。入のビューも黙って切にする)と、入のビューの控えの手入れ
        has_tsbb = tsbb_available()
        states = tsbb_states()
        if states:
            if not has_tsbb:
                states.clear()
            for panel in list(states.keys()):
                st = states[panel]
                try:
                    if not cmds.modelPanel(panel, exists=True):
                        states.pop(panel, None)
                        continue
                    cur = panel_camera(panel)
                    base = st.get("base")
                    if st.get("applied") and cur and cur != st["applied"]:
                        st["base"] = cur            # ほかの操作(パネルのメニューなど)でカメラが替わった = それが「選んでいるカメラ」
                    elif not base or not cmds.objExists(base):
                        st["base"] = cur            # 選んでいたカメラが無くなった(シーンを開き直した等)
                    tsbb_apply(panel)
                except Exception:
                    pass
            self.tsbb_changed()
        for panel in visible_model_panels():
            if panel in excluded:
                continue
            try:
                bar = menu_bar_of(panel)
                if bar is None or not bar.isVisible() or in_own_window(bar):
                    continue
                sw = self._items.get(panel)
                if sw is None or not sw.alive() or sw.bar is not bar:
                    if sw is not None:
                        sw.dispose()
                    # 同じ行に残っている切替(止め損ねた古い版の物)を片付けてから作る = 1 つのビューに 1 つだけ
                    for old in bar.findChildren(QtWidgets.QWidget, WIDGET_NAME):
                        if _alive(old):
                            old.hide()
                            old.setObjectName(u"")
                            old.deleteLater()
                    sw = _Switch(bar, panel)
                    self._items[panel] = sw
                sw.sync(cams, panel_camera(panel), has_tsbb, states.get(panel))
                seen.add(panel)
            except Exception as e:      # 1 つのビューで失敗しても、ほかのビューは続ける
                _log(u"{}: {}".format(panel, e), once=panel + str(e)[:60])
        for panel in list(self._items.keys()):
            if panel not in seen:
                self._items.pop(panel).dispose()
