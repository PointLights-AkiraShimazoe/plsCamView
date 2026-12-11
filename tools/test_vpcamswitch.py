# -*- coding: utf-8 -*-
# 0.9.3: Maya 標準のビューポートのカメラ切替(vpcamswitch)。plsCamView と plsFxView の両方に同じファイルが入る。
#   ここで見る事: 置き方の計算 / 2 つのツール(同じファイルの写し 2 つ)が同時に入っても本体は 1 つ・版の新しい方が動く /
#   入り切りは共通の設定 1 つ / 使うツールが無くなったら止まる
import importlib.util, io, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'scripts', 'plsCamView', 'vpcamswitch.py')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SHARED_SHA256 = 'b3d444580dfd3654c4c906eac0c6db283e82b44f5946b8e68d3900a42c1abd70'


class FakeCmds(object):
    store = {}          # optionVar は Maya 1 つで共通

    def optionVar(self, **kw):
        if 'exists' in kw:
            return kw['exists'] in self.store
        if 'q' in kw:
            return self.store.get(kw['q'], 0)
        if 'iv' in kw:
            self.store[kw['iv'][0]] = kw['iv'][1]

    def about(self, **kw):
        return False


class FakeManager(object):
    made = []

    def __init__(self, parent=None):
        self.stopped = False
        self.refreshed = 0
        FakeManager.made.append(self)

    def shutdown(self):
        self.stopped = True

    def refresh_now(self):
        self.refreshed += 1


def load(name, api):
    spec = importlib.util.spec_from_file_location(name, SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.cmds = FakeCmds()
    mod.API_VERSION = api
    mod._alive = lambda obj: obj is not None and not getattr(obj, 'stopped', False)
    mod._main_window = lambda: None

    class M(FakeManager):
        def __init__(self, parent=None):
            FakeManager.__init__(self, parent)
            self.api_version = api
            self.made_by = name
    mod._Manager = M
    return mod


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = load('vp_layout', 1)

    def test_centered_when_there_is_room(self):
        # 行 2444・メニューの右端 444。欄 285 + 矢印 (24 + 6) x 2 = 345 → 中央
        x, combo, arrows = self.v.layout_switch(2444, 444, 285, 24, 6, 120, 18)
        self.assertTrue(arrows)
        self.assertEqual(combo, 285)
        self.assertEqual(x, round((2444 - 345) / 2.0))

    def test_pushed_right_of_the_menus(self):
        # 4 分割(行 1219): 中央(437)はメニューに当たる → メニューの右へ寄せる
        x, combo, arrows = self.v.layout_switch(1219, 444, 285, 24, 6, 120, 18)
        self.assertEqual((x, combo, arrows), (462, 285, True))

    def test_shrinks_then_drops_arrows_then_hides(self):
        v = self.v
        x, combo, arrows = v.layout_switch(700, 444, 285, 24, 6, 120, 18)          # 余り 220 → 欄を縮める
        self.assertTrue(arrows)
        self.assertEqual(combo, 220 - 60)
        self.assertEqual(x, 462)
        self.assertLessEqual(x + combo + 60, 700 - 18)
        x, combo, arrows = v.layout_switch(640, 444, 285, 24, 6, 120, 18)          # 余り 160 → 矢印を外す
        self.assertFalse(arrows)
        self.assertEqual(combo, 160)
        self.assertIsNone(v.layout_switch(580, 444, 285, 24, 6, 120, 18))          # 余り 100 < 120 → 出さない
        self.assertIsNone(v.layout_switch(400, 444, 285, 24, 6, 120, 18))          # メニューだけで一杯

    def test_never_overlaps_menus_or_right_edge(self):
        v = self.v
        for width in range(300, 2600, 37):
            got = v.layout_switch(width, 444, 285, 24, 6, 120, 18)
            if got is None:
                continue
            x, combo, arrows = got
            total = combo + (60 if arrows else 0)
            self.assertGreaterEqual(x, 444 + 18, width)
            self.assertLessEqual(x + total, width - 18, width)
            self.assertGreaterEqual(combo, 120, width)


class TwoTools(unittest.TestCase):
    def setUp(self):
        sys.modules.pop('_pls_vpcamswitch_registry', None)
        FakeCmds.store = {}
        FakeManager.made = []

    def test_same_version_runs_once(self):
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        self.assertTrue(cam.install('plsCamView'))
        self.assertTrue(fx.install('plsFxView'))
        self.assertEqual(len(FakeManager.made), 1)                       # 本体は 1 つだけ
        self.assertEqual(FakeManager.made[0].made_by, 'plsCamView.vpcamswitch')
        self.assertGreaterEqual(FakeManager.made[0].refreshed, 1)        # 後から来た方は「描き直して」と言うだけ
        self.assertEqual(fx.owners(), ['plsCamView', 'plsFxView'])
        self.assertTrue(cam.is_running() and fx.is_running())

    def test_newer_version_takes_over_and_older_keeps_out(self):
        old = load('plsCamView.vpcamswitch', 1); new = load('plsFxView.vpcamswitch', 2)
        old.install('plsCamView')
        new.install('plsFxView')
        self.assertEqual(len(FakeManager.made), 2)
        self.assertTrue(FakeManager.made[0].stopped)                     # 古い版は止めてから
        self.assertFalse(FakeManager.made[1].stopped)
        self.assertEqual(FakeManager.made[1].made_by, 'plsFxView.vpcamswitch')
        old.install('plsCamView')                                        # 古い版がもう一度名乗っても、新しい版のまま
        old.apply()
        self.assertEqual(len(FakeManager.made), 2)
        self.assertFalse(FakeManager.made[1].stopped)

    def test_newer_first_then_older(self):
        new = load('plsFxView.vpcamswitch', 2); old = load('plsCamView.vpcamswitch', 1)
        new.install('plsFxView')
        old.install('plsCamView')
        self.assertEqual(len(FakeManager.made), 1)
        self.assertEqual(FakeManager.made[0].made_by, 'plsFxView.vpcamswitch')

    def test_uninstall_one_keeps_running_until_nobody_uses_it(self):
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        cam.install('plsCamView'); fx.install('plsFxView')
        self.assertTrue(cam.uninstall('plsCamView'))                     # plsFxView がまだ使っている
        self.assertFalse(FakeManager.made[0].stopped)
        self.assertFalse(fx.uninstall('plsFxView'))                      # 誰も使わない → 止まる
        self.assertTrue(FakeManager.made[0].stopped)
        self.assertFalse(fx.is_running())

    def test_one_shared_switch(self):
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        cam.install('plsCamView'); fx.install('plsFxView')
        self.assertTrue(cam.is_enabled() and fx.is_enabled())            # 設定が無ければ入
        self.assertFalse(cam.set_enabled(False))                         # 片方で切る
        self.assertFalse(fx.is_enabled())                                # → もう片方でも切
        self.assertTrue(FakeManager.made[0].stopped)
        self.assertFalse(fx.install('plsFxView'))                        # 切の間は、名乗っても動かない
        self.assertEqual(len(FakeManager.made), 1)
        self.assertTrue(fx.set_enabled(True))                            # もう片方で入れる
        self.assertEqual(len(FakeManager.made), 2)
        self.assertTrue(cam.is_running())

    def test_both_settings_screens_follow_a_change_from_either_side(self):
        # 入り切りが変わったら、2 つのツールの設定画面のスイッチが両方とも合う(右クリックで切ったときも同じ道を通る)
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        seen = []
        cam.add_listener('plsCamView', lambda on: seen.append(('cam', on)))
        fx.add_listener('plsFxView', lambda on: seen.append(('fx', on)))
        cam.install('plsCamView'); fx.install('plsFxView')
        fx.set_enabled(False)
        self.assertEqual(sorted(seen), [('cam', False), ('fx', False)])
        del seen[:]
        cam.set_enabled(True)
        self.assertEqual(sorted(seen), [('cam', True), ('fx', True)])

    def test_a_broken_listener_does_not_stop_the_other_tool(self):
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        seen = []
        def boom(on):
            raise RuntimeError('closed window')
        cam.add_listener('plsCamView', boom)
        fx.add_listener('plsFxView', lambda on: seen.append(on))
        cam.install('plsCamView'); fx.install('plsFxView')
        self.assertFalse(cam.set_enabled(False))                         # 落ちない
        self.assertEqual(seen, [False])
        self.assertFalse(cam.is_enabled())

    def test_uninstall_drops_the_listener(self):
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        seen = []
        cam.add_listener('plsCamView', lambda on: seen.append('cam'))
        fx.add_listener('plsFxView', lambda on: seen.append('fx'))
        cam.install('plsCamView'); fx.install('plsFxView')
        fx.uninstall('plsFxView')
        cam.set_enabled(False)
        self.assertEqual(seen, ['cam'])

    def test_panel_filters_from_both_tools(self):
        cam = load('plsCamView.vpcamswitch', 1); fx = load('plsFxView.vpcamswitch', 1)
        cam.install('plsCamView', panel_filter=lambda: {'modelPanel7'})
        fx.install('plsFxView', panel_filter=lambda: {'modelPanel9'})
        reg = sys.modules['_pls_vpcamswitch_registry']
        self.assertEqual(sorted(reg.panel_filters), ['plsCamView', 'plsFxView'])
        got = set()
        for fn in reg.panel_filters.values():
            got |= fn()
        self.assertEqual(got, {'modelPanel7', 'modelPanel9'})
        cam.uninstall('plsCamView')
        self.assertEqual(sorted(reg.panel_filters), ['plsFxView'])


class Source(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def rd(*p):
            with io.open(os.path.join(ROOT, *p), 'r', encoding='utf-8') as f:
                return f.read()
        cls.src = rd('scripts', 'plsCamView', 'vpcamswitch.py')
        cls.init = rd('scripts', 'plsCamView', '__init__.py')
        cls.ui = rd('scripts', 'plsCamView', 'ui.py')
        cls.i18n = rd('scripts', 'plsCamView', 'i18n.py')

    def test_self_contained(self):
        # 2 つのツールに同じ中身で入るので、ツールの中のモジュールを読み込まない
        import re
        bad = re.findall(r'^\s*(?:from \.|from plsFxView|from plsCamView|import plsFxView|import plsCamView)', self.src, flags=re.M)
        self.assertFalse(bool(bad), 'ツールの中のモジュールを読み込んでいる')

    def test_shared_copy_is_the_agreed_one(self):
        # plsFxView に入っている物と 1 文字も違わない事(同じ値を plsFxView 側のテストにも書いてある)。
        # 片方だけ直すと、先に動いた方の古い中身で動き続ける → 直す時は 2 つのツールの両方を同じ中身にし、API_VERSION を上げる
        import hashlib
        with open(SRC, 'rb') as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), SHARED_SHA256)

    def test_menu_bar_search(self):
        # 切り離したビュー(Tear Off Copy)は、行が 3 つ外側にある → 6 段まで探す。2 つより外では名前の合う行だけ
        self.assertIn('MENU_BAR_SEARCH_DEPTH = 6', self.src)
        self.assertIn('if bar.objectName() == panel or (depth < 3 and bar.parentWidget() is q):', self.src)
        body = self.src.split('def menu_bar_of(panel):')[1].split('\ndef ')[0]
        self.assertIn('keep = [w]', body)
        self.assertIn('bar._pls_keep = tuple(keep)', body)
        self.assertIn('keep.append(q)', body)

    def test_hooks(self):
        self.assertIn('vpcamswitch.install("plsCamView", panel_filter=own_view_panels, tsbb=_vp_tsbb())', self.init)
        self.assertIn('vpcamswitch.uninstall("plsCamView")', self.init)
        self.assertIn('vpcamswitch.add_listener("plsCamView", _on_viewport_camera_switch_changed)', self.init)
        self.assertIn('    _instance = ui.PlsCamViewWindow()\n    install_viewport_camera_switch()', self.init)
        # 読み直し(restart)の前に手を引く → 古いコードの本体が残らない
        body = self.init.split('def _teardown():')[1].split('\ndef ')[0]
        self.assertIn('uninstall_viewport_camera_switch()', body)

    def test_settings_toggle(self):
        ui = self.ui
        self.assertIn(u'self.vpCamSwitchChk = style.ToggleSwitch(tr(u"Maya のビューにカメラ切替"))', ui)
        self.assertIn('self.vpCamSwitchChk.toggled.connect(self._on_vp_cam_switch_changed)', ui)
        self.assertIn('set_viewport_camera_switch(self.vpCamSwitchChk.isChecked())', ui)
        self.assertIn('self.vpCamSwitchChk.setChecked(bool(viewport_camera_switch_enabled()))', ui)
        self.assertIn('for w in (self._countRow, self._layoutBox, self.startupCamChk, self.vpCamSwitchChk):', ui)
        self.assertEqual(ui.count('g.addWidget(self.vpCamSwitchChk,'), 2)
        body = ui.split('def set_vp_cam_switch(self, on):')[1].split('\n    def ')[0]
        self.assertIn('self._building = True', body)
        self.assertNotIn('set_viewport_camera_switch', body)        # 表示を合わせるだけ。書き戻すと 2 つのツールの間で往復する
        self.assertIn(u'u"Maya のビューにカメラ切替": u"Camera switch in Maya views"', self.i18n)


class Startup(unittest.TestCase):
    u"""scripts/userSetup.py(Maya の起動時に読まれる入口)。"""
    PATH = os.path.join(ROOT, 'scripts', 'userSetup.py')

    def run_it(self, batch=False, broken=False):
        import types
        calls = {'deferred': [], 'installed': 0}
        cmds = types.ModuleType('maya.cmds'); cmds.about = lambda **kw: batch
        utils = types.ModuleType('maya.utils'); utils.executeDeferred = lambda fn: calls['deferred'].append(fn)
        maya = types.ModuleType('maya'); maya.cmds = cmds; maya.utils = utils
        tool = types.ModuleType('plsCamView')
        def inst():
            if broken:
                raise RuntimeError('boom')
            calls['installed'] += 1
        tool.install_viewport_camera_switch = inst
        saved = {k: sys.modules.get(k) for k in ('maya', 'maya.cmds', 'maya.utils', 'plsCamView')}
        sys.modules.update({'maya': maya, 'maya.cmds': cmds, 'maya.utils': utils, 'plsCamView': tool})
        ns = {'__name__': '__main__'}
        try:
            with io.open(self.PATH, 'r', encoding='utf-8') as f:
                exec(compile(f.read(), self.PATH, 'exec'), ns)
            for fn in calls['deferred']:
                fn()
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        return calls, ns

    def test_gui_start_installs_after_startup(self):
        calls, ns = self.run_it()
        self.assertEqual(len(calls['deferred']), 1)                 # 起動の途中ではなく、起動が済んでから
        self.assertEqual(calls['installed'], 1)
        self.assertEqual([k for k in ns if 'pls' in k.lower()], [])  # 利用者の名前空間(__main__)に物を残さない

    def test_batch_does_nothing(self):
        calls, _ = self.run_it(batch=True)
        self.assertEqual(calls['deferred'], [])
        self.assertEqual(calls['installed'], 0)

    def test_failure_does_not_stop_maya(self):
        calls, _ = self.run_it(broken=True)                         # 例外が外へ出ない
        self.assertEqual(calls['installed'], 0)

    def test_does_not_open_the_window(self):
        with io.open(self.PATH, 'r', encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('.show(', src)
        self.assertIn('plsCamView.install_viewport_camera_switch()', src)


if __name__ == '__main__':
    unittest.main()
