# -*- coding: utf-8 -*-
# plsCamView 0.9.3 — Maya の起動時に 1 度だけ読まれる(モジュールの scripts フォルダにある userSetup.py は、
# 利用者自身の userSetup.py とは別に、Maya が全部実行する。利用者のファイルは置き換えない)。
#
# やること: Maya 標準のビューポートに、カメラの切替(‹ カメラ名 ›)を出す用意だけ。
#   ・ウィンドウは開かない。シーンには何も足さない
#   ・バッチ(mayapy / -batch)では何もしない
#   ・plsFxView も入っていれば、切替は 2 つのツールで 1 つだけ出る(入り切りも共通)
#   ・失敗しても Maya の起動は止めない
#   ・出したくないときは、plsCamView の「Maya のビューにカメラ切替」を切にする(切替の右クリックからも切にできる)
def _pls_camview_startup():
    try:
        import maya.cmds as cmds
        if cmds.about(batch=True):
            return
        import maya.utils

        def _go():
            try:
                import plsCamView
                plsCamView.install_viewport_camera_switch()
            except Exception as e:
                try:
                    print(u"[plsCamView] startup: {}".format(e))
                except Exception:
                    pass

        maya.utils.executeDeferred(_go)
    except Exception:
        pass


_pls_camview_startup()
del _pls_camview_startup
