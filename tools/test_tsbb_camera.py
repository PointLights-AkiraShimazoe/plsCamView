# -*- coding: utf-8 -*-
"""TSBB(TimeSliderBookmarkBar)のブックマークごとのカメラ指定との連携の試験。Cam / Fx 共通(PKG_DIR で対象パッケージを選ぶ)。

カメラ欄の横の「TSBB」スイッチ: 入の間、ブックマークにカメラの指定があるフレームはそのカメラ、無いフレームはカメラ欄で選んだカメラ(本人指示 2026-12-06)。
最優先の条件: TSBB が無い環境・古い TSBB の環境では、スイッチを出さず、エラーも出さない。
実 Maya は使わない(test_camera_new.py と同じ土台)。TSBB は、sys.modules に置いた偽のモジュールで代える。
これは「コード経路」の確認で、実 Maya での再生・Playblast の証明ではない。

使い方: PKG_DIR=<scripts/パッケージ> python3 tools/test_tsbb_camera.py
"""
import importlib
import os
import random
import shutil
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_show_views as T            # noqa: E402
from test_show_views import (FakeWin, viewsmod, vpmod, ui, app)   # noqa: E402
import test_camera_new as N            # noqa: E402

PKG = viewsmod.__name__.rsplit(".", 1)[0]
tsbbcam = importlib.import_module(PKG + ".tsbbcam")
MOD = "timeslider_bookmark_labels"

for _n in ("on_tsbb_changed", "_on_tsbb_time", "_kill_script_jobs"):
    setattr(FakeWin, _n, getattr(T.WindowCls, _n))
for _n in ("_remove_blast_watch", "_restore_view_manip"):      # plsFxView の片付けが呼ぶ物(この試験の土台には無い)
    if not hasattr(FakeWin, _n):
        setattr(FakeWin, _n, lambda self: None)


def fake_tsbb(segs=None, api=1, raises=False):
    u"""TSBB v1.0.2 の代わり。segs = [(start, stop, camera, bookmark), ...]"""
    m = types.ModuleType(MOD)
    if api is not None:
        m.CAMERA_API_VERSION = api
    m.__version__ = "1.0.2" if api else "1.0.1"
    m.rows = list(segs or [])
    m.clients = []
    m.calls = 0

    def camera_segments():
        m.calls += 1
        if raises:
            raise RuntimeError("tsbb broken")
        return list(m.rows)

    def camera_at_frame(frame=None):
        raise AssertionError("ビューア側は camera_segments で判定する")

    if api:
        m.camera_segments = camera_segments
        m.camera_at_frame = camera_at_frame
        m.register_camera_client = lambda name: m.clients.append(name)
    return m


def tsbb_reference(segs, frame):
    u"""TSBB 本体(v1.0.2)の camera_at_frame と同じ決まりを、そのまま書いた物。"""
    best = None
    for st, ed, cam, bm in segs:
        if st <= frame < ed + 1.0:
            k = (-st, ed - st, bm)
            if best is None or k < best[0]:
                best = (k, cam)
    return best[1] if best else None


class TsbbBase(unittest.TestCase):
    CAMS = ["persp", "front", "camA", "camB", "top"]

    def setUp(self):
        T.ShowViews.setUp(self)
        self.stub = N.CamStub(cams=list(self.CAMS))
        for m in (vpmod, viewsmod, ui, tsbbcam):
            m.cmds = self.stub
        self._saved_tsbb = sys.modules.pop(MOD, None)
        self._saved_path = list(sys.path)
        tsbbcam.clear_cache()
        self.addCleanup(self._tsbb_restore)

    _restore = T.ShowViews._restore

    def _tsbb_restore(self):
        sys.modules.pop(MOD, None)
        if self._saved_tsbb is not None:
            sys.modules[MOD] = self._saved_tsbb
        sys.path[:] = self._saved_path
        importlib.invalidate_caches()
        tsbbcam.clear_cache()

    def install(self, mod):
        sys.modules[MOD] = mod
        tsbbcam.clear_cache()
        return mod

    def build(self, n=2, data=None, cameras=None, views=None):
        win = FakeWin(dict(data or {}))
        win._tsbbWatch = tsbbcam.Watcher()
        win.data["views"] = views or [{"camera": (cameras or ["persp"] * n)[i], "poppedOut": False} for i in range(n)]
        tb = ui.ToolBox(win)
        self.addCleanup(tb.deleteLater)
        win.toolbox = tb
        tb.pull(dict(T.settings.DEFAULTS, **win.data))
        win.views = viewsmod.ViewManager(win, "mainLayout", title=win.title)
        win.views.build_from_settings()
        self.addCleanup(lambda: win.views.destroy_all())
        self.addCleanup(lambda: win._tsbbWatch.stop())
        win.refresh_cameras()
        win.on_tsbb_changed()
        self.stub.warnings[:] = []
        return win

    def bar(self, win, i):
        return win.views.views[i].bar

    def has_switch(self, bar):
        return bar.has_tsbb_switch()

    def switch(self, bar, on=True):
        u"""利用者が、カメラ欄の横の「TSBB」を押した。"""
        self.assertTrue(bar.has_tsbb_switch(), "スイッチが出ている")
        if bar.tsbbBtn.isChecked() != bool(on):
            bar.tsbbBtn.click()

    def no_tsbb_item(self, bar):
        u"""カメラ欄の中には、TSBB の項目を置かない(実カメラ + New だけ)。"""
        n = bar.combo.count()
        self.assertTrue(bar.combo.is_new_index(n - 1), "New は最後")
        self.assertEqual(bar.combo.real_indices(), list(range(n - 1)))
        for j in range(n):
            self.assertNotIn("TSBB", bar.combo.itemText(j))

    def pick(self, bar, text):
        i = [j for j in bar.combo.real_indices() if bar.combo.itemText(j) == text][0]
        bar.combo.setCurrentIndex(i)
        bar.combo.activated.emit(i)

    def cam(self, win, i):
        return win.views.views[i].viewport.get_camera()

    def tick(self, win, frame):
        tsbbcam.clear_cache()
        win._on_tsbb_time(frame)


class NoTsbb(TsbbBase):
    u"""TSBB が入っていない環境"""

    def test_no_switch_and_no_error(self):
        self.assertFalse(tsbbcam.available())
        self.assertFalse(tsbbcam.usable())
        self.assertIsNone(tsbbcam.camera_at(10))
        self.assertEqual(tsbbcam.segments(), [])
        self.assertFalse(tsbbcam.register())
        win = self.build(2)
        for i in range(2):
            bar = self.bar(win, i)
            self.assertFalse(self.has_switch(bar), "TSBB のスイッチは出ない")
            self.no_tsbb_item(bar)
        self.assertFalse(win._tsbbWatch.active(), "見張りは張らない")
        self.assertEqual(self.stub.warnings, [])
        self.assertNotIn(MOD, sys.modules, "TSBB を import しようとしない")

    def test_saved_tsbb_switch_is_dropped_silently(self):
        for key in ({"tsbb": True}, {"cameraSource": "tsbb"}):          # cameraSource = 項目だった頃(確認用の版)の設定
            win = self.build(views=[dict({"camera": "camA", "poppedOut": False}, **key), {"camera": "persp", "poppedOut": False}])
            v = win.views.views[0]
            self.assertFalse(v.tsbb_mode(), "TSBB が無いので、選んでいるカメラのまま開く")
            self.assertEqual(self.cam(win, 0), "camA")
            got = v.collect()
            self.assertNotIn("cameraSource", got); self.assertNotIn("tsbb", got)
            self.assertFalse(win._tsbbWatch.active())
            self.assertEqual(self.stub.warnings, [], "黙って戻す(警告も出さない)")
            self.tick(win, 5)                                   # 見張りの入口を直接呼んでも、何も起きない
            self.assertEqual(self.cam(win, 0), "camA")


class OldTsbb(TsbbBase):
    u"""TSBB v1.0.1 以前(カメラの API が無い)"""

    def test_loaded_old_module_shows_no_switch(self):
        self.install(fake_tsbb(api=None))
        self.assertFalse(tsbbcam.available())
        win = self.build(1)
        self.assertFalse(self.has_switch(self.bar(win, 0)))
        self.assertEqual(self.stub.warnings, [])

    def test_found_on_disk_but_old_gives_one_warning_and_stays(self):
        # まだ読み込まれていない古い TSBB が、ディスクの上にある(find_spec では見つかるが、API が無い)
        d = tempfile.mkdtemp(prefix="oldtsbb_")
        self.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
        with open(os.path.join(d, MOD + ".py"), "w") as f:
            f.write("__version__ = '1.0.1'\n")
        sys.path.insert(0, d)
        importlib.invalidate_caches()
        self.assertTrue(tsbbcam.available(), "調べるだけ(import しない)の段階では、ある と見える")
        self.assertNotIn(MOD, sys.modules)
        win = self.build(1, cameras=["camA"])
        bar = self.bar(win, 0)
        self.assertTrue(self.has_switch(bar))
        self.switch(bar, True)
        v = win.views.views[0]
        self.assertFalse(v.tsbb_mode(), "入れた時に使えないと分かる → 切のまま")
        self.assertEqual(self.cam(win, 0), "camA")
        self.assertEqual(bar.combo.display_text(), "camA")
        self.assertIsNone(bar.combo.tsbb_cam)
        self.assertEqual(len(self.stub.warnings), 1, "警告は 1 行だけ")
        self.assertFalse(win._tsbbWatch.active())
        bar = self.bar(win, 0)
        self.assertFalse(self.has_switch(bar), "使えないと分かった後は、スイッチも外す")
        self.assertFalse(bar.tsbb_on())
        self.assertEqual(self.cam(win, 0), "camA")


class WithTsbb(TsbbBase):
    u"""TSBB v1.0.2"""

    SEGS = [(1.0, 10.0, "camA", "bm1"), (11.0, 20.0, "camB", "bm2"), (15.0, 17.0, "front", "bm3"), (30.0, 40.0, "ghost", "bm4")]

    def test_switch_is_beside_the_camera_field_not_in_it(self):
        self.install(fake_tsbb(self.SEGS))
        win = self.build(2)
        bar = self.bar(win, 0)
        self.assertTrue(self.has_switch(bar))
        self.assertFalse(bar.tsbb_on(), "既定は切")
        self.no_tsbb_item(bar)
        self.assertEqual(bar.tsbbBtn.text(), "TSBB")
        self.assertTrue(bar.tsbbBtn.isCheckable())
        lay = bar.layout()
        order = [lay.itemAt(i).widget() for i in range(lay.count())]
        self.assertEqual(order.index(bar.tsbbBtn), order.index(bar.nextBtn) + 1, "カメラ欄(‹ 欄 ›)のすぐ横")
        # 左右ボタンは実カメラだけを回る(New は飛ばす)
        seen = set()
        for _ in range(len(bar.real_cameras()) + 2):
            bar.step_camera(1)
            seen.add(bar.combo.currentIndex())
        self.assertNotIn(bar.combo.count() - 1, seen)
        self.assertNotIn(MOD + "_never", sys.modules)

    def test_no_assignment_uses_the_picked_camera(self):
        m = self.install(fake_tsbb([]))
        win = self.build(1, cameras=["camA"])
        bar = self.bar(win, 0)
        self.switch(bar, True)
        v = win.views.views[0]
        self.assertTrue(v.tsbb_mode() and bar.tsbb_on())
        self.assertIn(tsbbcam.CLIENT, m.clients, "TSBB へ名乗る")
        for f in (1, 5, 100):
            self.tick(win, f)
            self.assertEqual(self.cam(win, 0), "camA")
            self.assertIsNone(bar.combo.tsbb_cam)
        self.stub.currentTime = lambda *a, **k: 100.0
        self.pick(bar, "top")                                # 入のまま、選ぶカメラを替える
        self.assertTrue(v.tsbb_mode())
        self.assertEqual(self.cam(win, 0), "top")
        self.assertEqual(self.stub.warnings, [])

    def test_bookmark_camera_inside_and_picked_camera_outside(self):
        u"""本人指示 2026-12-06: 指定があるフレームは TSBB のカメラ、指定が無いフレームは、カメラ欄で選んだカメラ。"""
        self.install(fake_tsbb(self.SEGS))
        win = self.build(2, cameras=["persp", "top"])
        saves = win.saves
        bar = self.bar(win, 0)
        self.stub.currentTime = lambda *a, **k: 3.0
        self.switch(bar, True)
        v = win.views.views[0]
        self.assertTrue(v.tsbb_mode() and win._tsbbWatch.active())
        self.assertEqual(self.cam(win, 0), "camA", "入れた時に、今のフレームのカメラへすぐ合わせる")
        self.assertEqual(bar.combo.display_text(), "persp", "欄で選んでいるカメラは変わらない")
        self.assertEqual(bar.combo.tsbb_cam, "camA", "表示は TSBB · camA")
        # 25・50 = ブックマークの外、35 = 存在しないカメラの指定 → 選んでいるカメラ(persp)
        expect = {5: "camA", 10.5: "camA", 11: "camB", 14: "camB", 15: "front", 17.9: "front", 18: "camB", 25: "persp", 35: "persp", 12: "camB", 50: "persp"}
        for f in (5, 10.5, 11, 14, 15, 17.9, 18, 25, 35, 12, 50):
            self.tick(win, f)
            self.assertEqual(self.cam(win, 0), expect[f], "frame %s" % f)
            self.assertEqual(bar.combo.display_text(), "persp")
            self.assertEqual(bar.combo.tsbb_cam, None if expect[f] == "persp" else expect[f], "frame %s" % f)
        self.assertEqual(self.cam(win, 1), "top", "スイッチが切のビューは変わらない")
        self.assertEqual(win.saves, saves, "切り替えのたびに設定を保存しない")
        self.tick(win, 12)
        got = v.collect()
        self.assertTrue(got.get("tsbb")); self.assertNotIn("cameraSource", got)
        self.assertEqual(got.get("camera"), "persp", "設定に残すのは、選んでいるカメラ(ブックマークのカメラではない)")
        self.assertEqual(self.stub.warnings, [])

    def test_picking_a_camera_keeps_the_switch_on(self):
        self.install(fake_tsbb(self.SEGS))
        win = self.build(1, cameras=["persp"])
        bar = self.bar(win, 0)
        self.switch(bar, True)
        self.tick(win, 5)
        self.assertEqual(self.cam(win, 0), "camA")
        self.stub.currentTime = lambda *a, **k: 5.0
        self.pick(bar, "top")                                # 指定があるフレームで選ぶ: ビューは TSBB のカメラのまま、選んでいるカメラだけ替わる
        v = win.views.views[0]
        self.assertTrue(v.tsbb_mode() and bar.tsbb_on())
        self.assertEqual(self.cam(win, 0), "camA")
        self.assertEqual(bar.combo.display_text(), "top")
        self.assertEqual(bar.combo.tsbb_cam, "camA")
        self.tick(win, 25)                                   # 指定が無いフレーム → 選んだカメラ
        self.assertEqual(self.cam(win, 0), "top")
        self.assertIsNone(bar.combo.tsbb_cam)
        self.stub.currentTime = lambda *a, **k: 25.0
        bar.step_camera(1)                                   # 指定が無いフレームで ‹ › → その場で替わる
        self.assertEqual(self.cam(win, 0), bar.combo.display_text())
        self.assertNotEqual(self.cam(win, 0), "top")
        self.assertEqual(v.collect().get("camera"), bar.combo.display_text())

    def test_switch_off_returns_to_the_picked_camera(self):
        self.install(fake_tsbb(self.SEGS))
        win = self.build(1, cameras=["persp"])
        bar = self.bar(win, 0)
        self.switch(bar, True)
        self.tick(win, 12)
        self.assertEqual(self.cam(win, 0), "camB")
        self.switch(bar, False)
        v = win.views.views[0]
        self.assertFalse(v.tsbb_mode() or bar.tsbb_on())
        self.assertEqual(self.cam(win, 0), "persp", "切にしたら、選んでいるカメラへ戻る")
        self.assertIsNone(bar.combo.tsbb_cam)
        self.assertFalse(win._tsbbWatch.active(), "入のビューが無くなったら、見張りを外す")
        self.tick(win, 5)
        self.assertEqual(self.cam(win, 0), "persp")
        got = v.collect()
        self.assertNotIn("tsbb", got); self.assertNotIn("cameraSource", got)
        self.assertTrue(self.has_switch(bar), "スイッチは出たまま")

    def test_saved_switch_restores_and_follows(self):
        self.install(fake_tsbb(self.SEGS))
        self.stub.currentTime = lambda *a, **k: 12.0
        for key in ({"tsbb": True}, {"cameraSource": "tsbb"}):
            win = self.build(views=[dict({"camera": "persp", "poppedOut": False}, **key)])
            v = win.views.views[0]
            bar = self.bar(win, 0)
            self.assertTrue(v.tsbb_mode() and win._tsbbWatch.active())
            self.assertTrue(bar.tsbb_on() and self.has_switch(bar))
            self.assertEqual(self.cam(win, 0), "camB")
            self.assertEqual(bar.combo.display_text(), "persp")
            self.assertEqual(v.collect().get("camera"), "persp")
            self.tick(win, 25)
            self.assertEqual(self.cam(win, 0), "persp")

    def test_camera_list_refresh_keeps_both(self):
        u"""カメラの一覧を読み直しても、選んでいるカメラと、今見ている TSBB のカメラはそのまま。"""
        self.install(fake_tsbb(self.SEGS))
        self.stub.currentTime = lambda *a, **k: 12.0
        win = self.build(1, cameras=["top"])
        bar = self.bar(win, 0)
        self.switch(bar, True)
        self.assertEqual(self.cam(win, 0), "camB")
        win.refresh_cameras()
        bar = self.bar(win, 0)
        self.assertEqual(self.cam(win, 0), "camB")
        self.assertEqual(bar.combo.display_text(), "top")
        self.assertTrue(bar.tsbb_on())
        self.assertEqual(win.views.views[0].collect().get("camera"), "top")

    def test_tsbb_errors_are_swallowed(self):
        self.install(fake_tsbb(self.SEGS, raises=True))
        win = self.build(1, cameras=["camA"])
        self.switch(self.bar(win, 0), True)
        for f in (5, 12):
            self.tick(win, f)
            self.assertEqual(self.cam(win, 0), "camA")
        self.assertEqual(self.stub.warnings, [])

    def test_close_removes_watch(self):
        self.install(fake_tsbb(self.SEGS))
        win = self.build(1)
        self.switch(self.bar(win, 0), True)
        self.assertTrue(win._tsbbWatch.active())
        win._kill_script_jobs()
        self.assertFalse(win._tsbbWatch.active())

    def test_after_switch_work_is_deferred_and_merged(self):
        u"""ゲートの表示などの後始末は、時間のコールバックの中ではやらない(手が空いた時に、ビューごとに 1 回)。"""
        self.install(fake_tsbb(self.SEGS))
        win = self.build(1, cameras=["persp"])
        self.switch(self.bar(win, 0), True)
        app.processEvents()
        calls = []
        orig = win.apply_view_settings
        win.apply_view_settings = lambda view, seed_show=False: calls.append(view.index)
        try:
            for f in (5, 12, 16, 19, 25):
                self.tick(win, f)
            self.assertEqual(calls, [], "切り替えの最中には呼ばない")
            self.assertEqual(self.cam(win, 0), "persp")
            app.processEvents()
            self.assertEqual(calls, [0], "まとめて 1 回")
        finally:
            win.apply_view_settings = orig

    def test_two_views_follow_independently(self):
        self.install(fake_tsbb(self.SEGS))
        win = self.build(2, cameras=["persp", "top"])
        self.switch(self.bar(win, 0), True)
        self.switch(self.bar(win, 1), True)
        self.tick(win, 12)
        self.assertEqual([self.cam(win, 0), self.cam(win, 1)], ["camB", "camB"])
        self.tick(win, 25)
        self.assertEqual([self.cam(win, 0), self.cam(win, 1)], ["persp", "top"], "指定が無いフレームは、それぞれの選んでいるカメラ")
        self.switch(self.bar(win, 1), False)
        self.tick(win, 5)
        self.assertEqual([self.cam(win, 0), self.cam(win, 1)], ["camA", "top"])
        self.assertTrue(win._tsbbWatch.active())


class Rule(unittest.TestCase):
    def test_pick_matches_tsbb_rule(self):
        rnd = random.Random(7)
        for _ in range(300):
            segs = []
            for k in range(rnd.randint(0, 6)):
                st = float(rnd.randint(0, 30)); ed = st + rnd.randint(0, 12)
                segs.append((st, ed, "cam%d" % rnd.randint(0, 3), "bm%d" % k))
            for f in [rnd.uniform(-2, 45) for _ in range(8)] + [s[0] for s in segs] + [s[1] + 0.999 for s in segs] + [s[1] + 1.0 for s in segs]:
                self.assertEqual(tsbbcam.pick(segs, f), tsbb_reference(segs, f))

    def test_watcher_swallows_errors_and_stops_twice(self):
        w = tsbbcam.Watcher()
        w._func = lambda frame: 1 / 0
        w._fire(None)                 # 例外は外へ出ない
        w.stop(); w.stop()
        self.assertFalse(w.active())


if __name__ == "__main__":
    unittest.main(verbosity=1)
