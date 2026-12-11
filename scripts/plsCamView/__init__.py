# -*- coding: utf-8 -*-
u"""
plsCamView
==========
Maya のメインウィンドウから分離した、ツールボックス付きカメラビュー。

使い方
------
    import plsCamView
    plsCamView.show()

    plsCamView.restart()         # コードを更新したとき(Maya 再起動は不要)
    plsCamView.reset_settings()  # 設定を初期化して開き直す
    plsCamView.playblast_mp4()   # このビューを MP4 に書き出す(ツールボックスの設定を使用)

パッケージを他のパッケージの配下に置いた場合は、その位置に合わせて
import してください(例: `from mytools.anim import plsCamView`)。
モジュール名は実行時に動的解決しているので、どこに置いても動きます。

【注意】`importlib.reload(plsCamView)` では ui / viewport などのサブモジュールが
古いままになります。コードを更新したら restart() を使ってください。
restart() はパッケージ自身も含めて sys.modules から破棄し、親パッケージが
保持している古いモジュール参照も消してから読み直します。

インストール
------------
同梱の plsCamView_install.py を Maya のビューポートへドラッグ&ドロップし、[Install] を
押してください。手動で入れる場合は、このフォルダごと Maya の scripts パス上に
置くだけで動きます。
"""
from __future__ import absolute_import

__version__ = "0.9.4"

_instance = None


def _restore_language():
    u"""保存済みの UI 言語を show の入口で復元する(v1.8.2)。
    ビュー領域のプレースホルダ(「すべてのビューがポップアウト中です」)はツールボックス生成
    (そこでも set_language する)より前に作られるため、ここで読まないと初回 show だけ
    保存済みの ja/en が反映されず system のままになる(1.8.1 の既知事項の修正)。
    settings が読めない場合は現状維持(既定 system)。表示用の状態だけで、失敗しても show を止めない。"""
    try:
        from . import settings as _st
        from . import i18n as _i18n
        from . import style as _style
        data = _st.load() or {}
        _i18n.set_language(str(data.get("language", "system")))
        # UI 倍率(0.9.x)もスタイル生成前に復元する(ToolBox 側でも同じ値を再適用する)
        _style.set_ui_scale(data.get("uiScale", _style.UI_SCALE_DEFAULT))
    except Exception:
        pass


def _disk_version():
    u"""ディスク上(インストール先)の __init__.py の __version__。読めなければ None。
    import 済みのこの値(__version__)はディスクを更新しても変わらないため、
    show() の入口で両者を比べて更新の取りこぼしを検出する。"""
    import io
    import os
    import re
    try:
        p = os.path.splitext(os.path.abspath(__file__))[0] + ".py"
        with io.open(p, "r", encoding="utf-8") as f:
            m = re.search(r'__version__\s*=\s*[\'"]([^\'"]+)[\'"]', f.read())
        return m.group(1) if m else None
    except Exception:
        return None


# --------------------------------------------------------------------------
def show():
    u"""ウィンドウを表示(既に開いていれば前面へ)。
    インストールでディスクが新しくなっていれば restart() で読み直してから開く
    (import キャッシュのせいで「更新したのに変わらない」を防ぐ。版が同じなら何もしない)。"""
    global _instance
    disk = _disk_version()
    if disk and disk != __version__:
        print(u"[plsCamView] 更新を検出: ロード中 v{} → ディスク v{}。読み直します。".format(
            __version__, disk))
        return restart()     # 新モジュールの show() が開く(版が揃うので再帰しない)
    _restore_language()      # プレースホルダ等はツールボックス生成前に作られるため、先に復元する
    from . import ui

    print(u"[plsCamView] v{} ({})".format(__version__, __name__))

    if _instance is not None:
        try:
            if _instance.exists():
                _instance.show()
                return _instance
        except Exception:
            pass
        try:
            _instance.close()
        except Exception:
            pass
        _instance = None

    _instance = ui.PlsCamViewWindow()
    install_viewport_camera_switch()     # 0.9.3: 起動時(userSetup.py)に入れ損ねていても、ここで入る(もう動いていれば何もしない)
    return _instance


def close():
    u"""ウィンドウを閉じる。"""
    global _instance
    if _instance is not None:
        try:
            _instance.close()
        except Exception:
            pass
    _instance = None
    try:
        from . import ui
        ui.cleanup_stale_ui()
    except Exception:
        pass


def instance():
    return _instance


# ---- 0.9.3: Maya 標準のビューポートにカメラの切替を出す(vpcamswitch。plsFxView と共通の仕組み) ----
#   ・本体(見張り役)は Maya に 1 つだけ。plsFxView がもう動かしていれば、こちらは名乗るだけで何も足さない
#   ・入り切りは 2 つのツールで共通(Maya の optionVar)。どちらの設定画面で変えても両方に効く
#   ・このツール自身のウィンドウの中のビューには出さない(自前のカメラバーがある)
def own_view_panels():
    u"""plsCamView のウィンドウが持っているビュー(modelPanel)の名前。ここには切替を出さない。"""
    out = set()
    try:
        win = _instance
        if win is not None and win.exists():
            for v in win.views.each_viewport():
                if v.panel:
                    out.add(v.panel)
    except Exception:
        pass
    return out


def _on_viewport_camera_switch_changed(on):
    u"""入り切りが変わった(plsFxView の設定・右クリックからも来る) → 設定画面のスイッチを合わせる。"""
    try:
        win = _instance
        if win is not None and win.exists():
            win.sync_viewport_camera_switch(bool(on))
    except Exception:
        pass


def _vp_tsbb():
    u"""Maya のビューのカメラ切替へ渡す、TSBB との受け渡し(このツールの tsbbcam)。読めなければ None(= [TSBB] のスイッチを出さない)。"""
    try:
        from . import tsbbcam
        return tsbbcam
    except Exception:
        return None


def install_viewport_camera_switch():
    u"""Maya 標準のビューポートにカメラの切替を出す。plsFxView がもう出していれば、何もしない(1 つのビューに 1 つ)。"""
    try:
        from . import vpcamswitch
        vpcamswitch.add_listener("plsCamView", _on_viewport_camera_switch_changed)
        return vpcamswitch.install("plsCamView", panel_filter=own_view_panels, tsbb=_vp_tsbb())
    except Exception as e:
        print(u"[plsCamView] カメラの切替を Maya のビューに出せませんでした: {}".format(e))
        return False


def uninstall_viewport_camera_switch():
    u"""このツールは「使わない」と名乗る(plsFxView が使っていれば、切替はそのまま残る)。"""
    try:
        from . import vpcamswitch
        return vpcamswitch.uninstall("plsCamView")
    except Exception:
        return False


def viewport_camera_switch_enabled():
    try:
        from . import vpcamswitch
        return vpcamswitch.is_enabled()
    except Exception:
        return False


def set_viewport_camera_switch(on):
    u"""入り切り(plsFxView と共通の設定)。"""
    try:
        from . import vpcamswitch
        vpcamswitch.add_listener("plsCamView", _on_viewport_camera_switch_changed)
        vpcamswitch.install("plsCamView", panel_filter=own_view_panels, tsbb=_vp_tsbb())
        return vpcamswitch.set_enabled(bool(on))
    except Exception as e:
        print(u"[plsCamView] カメラの切替の設定を変えられませんでした: {}".format(e))
        return False


def playblast_mp4(**overrides):
    u"""
    開いている plsCamView のビューを、ツールボックスの MP4 設定で書き出す。
    キーワード引数で上書きできる(output_path / width / height / fps / crf /
    preset / quality / show_ornaments / off_screen / optimize_viewport /
    keep_frames / open_after / ffmpeg_path / start_frame / end_frame)。

        import plsCamView
        plsCamView.playblast_mp4(output_path="D:/out/shot01.mp4")

    Returns: (ok, message, output_path)
    """
    win = _instance
    if win is None or not win.exists():
        win = show()
    return win.do_playblast_mp4(**overrides)


def _clear_instance():
    u"""ui 側の終了処理から呼ばれる内部関数。"""
    global _instance
    _instance = None


def version():
    return __version__


# --------------------------------------------------------------------------
def reset_settings():
    u"""保存済み設定を削除して開き直す。"""
    from . import settings as st
    close()
    st.reset()
    return show()


def _teardown():
    u"""ウィンドウ・MEL フック・残骸 UI をすべて片付ける。"""
    # 0.9.3: 読み直しの前に「使わない」と名乗る。使うツールが他に無ければ古い本体は止まり、読み直した後の
    # show() で新しいコードの本体が動く(plsFxView が使っていれば、切替はそのまま残る)。
    uninstall_viewport_camera_switch()
    try:
        from . import playblast_hook as _pbh
        _pbh.uninstall()
    except Exception:
        pass
    try:
        close()
    except Exception as e:
        print(u"[plsCamView] close 時のエラー(無視): {}".format(e))
    try:
        from . import ui as _ui
        _ui.cleanup_stale_ui()
    except Exception:
        pass


def _purge_modules():
    u"""
    このパッケージを sys.modules から取り除く。

    親パッケージがある場合、それは属性として古いモジュールオブジェクトを
    持っている。sys.modules を消すだけでは `from <parent> import plsCamView` が
    その古い属性を返してしまうため、親の属性も併せて削除する。
    """
    import sys

    pkg = __name__
    if "." in pkg:
        parent_name, child = pkg.rsplit(".", 1)
        parent = sys.modules.get(parent_name)
        if parent is not None and hasattr(parent, child):
            try:
                delattr(parent, child)
            except Exception:
                pass

    removed = []
    for name in list(sys.modules.keys()):
        if name == pkg or name.startswith(pkg + "."):
            del sys.modules[name]
            removed.append(name)
    return removed


def restart():
    u"""
    Maya を再起動せずに、ディスク上の最新コードで開き直す。

        import plsCamView
        plsCamView.restart()

    パッケージ自身(__init__.py)も含めて完全に読み直すので、
    どのファイルを更新した場合でもこれ 1 つで反映される。
    """
    import importlib

    _teardown()
    removed = _purge_modules()
    print(u"[plsCamView] restart: {} 個のモジュールを破棄して読み直します。".format(
        len(removed)))

    mod = importlib.import_module(__name__)
    return mod.show()


def reload_all():
    u"""
    コード更新後の入れ替え(restart() の別名)。
    以前はサブモジュールのみを破棄していたが、__init__.py の変更が
    反映されないため restart() と同じ動作に統一した。
    """
    return restart()
