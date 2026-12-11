# -*- coding: utf-8 -*-
u"""TSBB(TimeSliderBookmarkBar)の「ブックマークごとのカメラ指定」との連携(0.9.4)。

カメラ欄の横の「TSBB」スイッチを入にすると、再生・スクラブ・Playblast の間、ブックマークにカメラの指定があるフレームでは、そのカメラへ切り替わる。
指定が無いフレームは、カメラ欄で選んだカメラ(本人指示 2026-12-06。それまでは、カメラ欄の中の「TSBB」という項目だった)。

最優先の決まり: **TSBB が無い環境・古い TSBB(v1.0.1 以前)の環境では、何も出さず、エラーも出さない。**
  ・このファイルの関数は、例外を外へ出さない(import 失敗・古い版・TSBB 側の例外は、すべて「無い」として扱う)。
  ・TSBB を import するのは、利用者が「TSBB」を入にした時(と、その設定を復元する時)だけ。
    カメラ欄を作るだけの場面では、あるかどうかを調べるだけ(find_spec)。
"""
from __future__ import absolute_import, division, print_function

import sys
import time as _time

try:
    import maya.cmds as cmds
except Exception:            # pragma: no cover  (Maya の外の試験)
    cmds = None

CLIENT = "plsCamView"                       # TSBB へ名乗る名前(.mod のモジュール名と同じ)
_MOD = "timeslider_bookmark_labels"         # TSBB のモジュール名
_MIN_API = 1                                # TSBB v1.0.2 の CAMERA_API_VERSION


def _module(load=False):
    u"""連携できる TSBB のモジュール。無ければ None(例外は出さない)。load=False の時は、読み込み済みの物だけを見る。"""
    try:
        m = sys.modules.get(_MOD)
        if m is None:
            if not load:
                return None
            import importlib
            m = importlib.import_module(_MOD)
        if int(getattr(m, "CAMERA_API_VERSION", 0) or 0) < _MIN_API:
            return None                     # v1.0.1 以前の TSBB は連携なし
        if not callable(getattr(m, "camera_segments", None)) and not callable(getattr(m, "camera_at_frame", None)):
            return None
        return m
    except Exception:
        return None


def available():
    u"""カメラ欄に「TSBB」を出すか。TSBB を import せずに調べる(読み込み済みなら、版まで見る)。"""
    try:
        if _MOD in sys.modules:
            return _module() is not None
        import importlib.util
        return importlib.util.find_spec(_MOD) is not None
    except Exception:
        return False


def usable():
    u"""「TSBB」を選んだ時の確認。TSBB を読み込んで、カメラの API があるかまで見る。"""
    return _module(load=True) is not None


def register():
    u"""TSBB が読み込み済みなら名乗る(任意。名乗らなくても TSBB は .mod の名前で見つける)。"""
    try:
        m = sys.modules.get(_MOD)
        f = getattr(m, "register_camera_client", None) if m is not None else None
        if callable(f):
            f(CLIENT)
            return True
    except Exception:
        pass
    return False


# ---- どのフレームでどのカメラか ------------------------------------------------------------
_cache = {"at": -1.0e9, "segs": []}
CACHE_SECONDS = 0.25      # ブックマークの一覧を覚えておく長さ(再生中に毎コマ問い合わせない。編集・Undo は、この時間の内に反映される)


def clear_cache():
    _cache["at"] = -1.0e9
    _cache["segs"] = []


def segments(max_age=CACHE_SECONDS):
    u"""[(start, stop, camera, bookmark), ...]。TSBB が無い・失敗した時は []。"""
    now = _time.time()
    if 0.0 <= now - _cache["at"] <= max_age:
        return _cache["segs"]
    segs = []
    m = _module(load=True)
    if m is not None:
        try:
            f = getattr(m, "camera_segments", None)
            if callable(f):
                for row in (f() or []):
                    try:
                        segs.append((float(row[0]), float(row[1]), row[2], row[3]))
                    except Exception:
                        continue
        except Exception:
            segs = []
    _cache["at"] = now
    _cache["segs"] = segs
    return segs


def pick(segs, frame):
    u"""TSBB の camera_at_frame と同じ決まり: frame を含む物のうち、開始が一番遅い物 → 範囲が短い物 → ノード名の順。無ければ None。"""
    best = None
    try:
        f = float(frame)
    except Exception:
        return None
    for st, ed, cam, bm in segs:
        if not cam:
            continue
        if st <= f < ed + 1.0:
            k = (-st, ed - st, str(bm))
            if best is None or k < best[0]:
                best = (k, cam)
    return best[1] if best else None


def camera_at(frame=None):
    u"""そのフレーム(省略時は今のフレーム)で使うカメラの transform 名。無い・分からない時は None(例外は出さない)。"""
    try:
        if frame is None:
            if cmds is None:
                return None
            frame = cmds.currentTime(q=True)
        cam = pick(segments(), frame)
        return cam or None
    except Exception:
        return None


def _long_transform(name):
    u"""カメラ(transform でも shape でも)の transform のフルパス。無ければ None。"""
    try:
        if not name or cmds is None or not cmds.objExists(name):
            return None
        if cmds.nodeType(name) == "camera":
            par = cmds.listRelatives(name, parent=True, fullPath=True) or []
            return par[0] if par else None
        got = cmds.ls(name, long=True) or []
        return got[0] if got else None
    except Exception:
        return None


def same_camera(a, b):
    u"""2 つの名前が同じカメラを指すか(transform / shape・短い名前 / フルパスの違いを吸収する)。"""
    if not a or not b:
        return False
    if a == b:
        return True
    la, lb = _long_transform(a), _long_transform(b)
    return bool(la) and la == lb


# ---- 時間の見張り ------------------------------------------------------------------------
class Watcher(object):
    u"""時間が変わるたびに func(frame) を呼ぶ(再生・スクラブ・Playblast)。
    Maya の API のコールバック(その場で呼ばれるので、絵が 1 コマ遅れない)。使えない時は scriptJob の timeChanged。
    func の中の例外は外へ出さない。"""

    def __init__(self):
        self._id = None
        self._job = None
        self._func = None

    def active(self):
        return self._id is not None or self._job is not None

    def start(self, func):
        self._func = func
        if self.active():
            return True
        try:
            import maya.api.OpenMaya as om
            self._id = om.MDGMessage.addTimeChangeCallback(self._fire)
            return True
        except Exception:
            self._id = None
        try:
            self._job = cmds.scriptJob(event=["timeChanged", self._fire], killWithScene=False)
            return True
        except Exception:
            self._job = None
        return False

    def stop(self):
        cid, self._id = self._id, None
        if cid is not None:
            try:
                import maya.api.OpenMaya as om
                om.MMessage.removeCallback(cid)
            except Exception:
                pass
        job, self._job = self._job, None
        if job is not None:
            try:
                if cmds.scriptJob(exists=job):
                    cmds.scriptJob(kill=job, force=True)
            except Exception:
                pass
        self._func = None

    def _fire(self, *args):
        func = self._func
        if func is None:
            return
        frame = None
        try:
            if args and hasattr(args[0], "asUnits"):
                import maya.api.OpenMaya as om
                frame = args[0].asUnits(om.MTime.uiUnit())
        except Exception:
            frame = None
        try:
            func(frame)
        except Exception:
            pass
