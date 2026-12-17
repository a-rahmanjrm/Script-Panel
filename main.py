"""Script Panel: a hidden edge panel of scripts for Windows.

Hover the handle on the screen edge (or press Ctrl+Shift+Space) to open it.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time

from PySide6.QtCore import (QLockFile, QMimeData, QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

import core
import winapi

PANEL_W = 424  # 400px panel + 12px margin each side (matches the CSS)
HANDLE_W, HANDLE_H = 18, 128
OWN_PID = os.getpid()
IGNORED_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow",
                   "TopLevelWindowForOverflowXamlIsland", "XamlExplorerHostIslandWindow"}

log = logging.getLogger("scriptpanel")


def resource(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2F55F4"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)
    p.setBrush(QColor("white"))
    for y, w in ((18, 34), (30, 26), (42, 30)):
        p.drawRoundedRect(15, y, w, 6, 3, 3)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- edge handle

class Handle(QWidget):
    """The small pill on the screen edge. Hovering it (briefly) opens the panel."""
    activated = Signal()

    def __init__(self, edge: str):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint)
        self.edge = edge
        self.hover = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setToolTip("Scripts (Ctrl+Shift+Space)")
        self.dwell = QTimer(self, singleShot=True, interval=180)
        self.dwell.timeout.connect(lambda: self.underMouse() and self.activated.emit())

    def place(self, edge: str):
        self.edge = edge
        scr = QGuiApplication.primaryScreen()
        full, avail = scr.geometry(), scr.availableGeometry()
        y = avail.top() + (avail.height() - HANDLE_H) // 2
        x = full.right() + 1 - HANDLE_W if edge == "right" else full.left()
        self.setGeometry(QRect(x, y, HANDLE_W, HANDLE_H))
        self.update()

    def enterEvent(self, e):
        self.hover = True
        self.dwell.start()
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.dwell.stop()
        self.update()

    def mousePressEvent(self, e):
        self.activated.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = (10, 112) if self.hover else (6, 72)
        gap = 6
        x = self.width() - gap - w if self.edge == "right" else gap
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2F55F4") if self.hover else QColor(26, 34, 51, 150))
        p.drawRoundedRect(x, (self.height() - h) // 2, w, h, 3, 3)
        p.end()


# ---------------------------------------------------------------- bridge to the web UI

class Bridge(QObject):
    targetChanged = Signal(str)
    showPanel = Signal(bool)
    closeRequested = Signal()
    setEdge = Signal(str)

    def __init__(self, app: "PanelApp"):
        super().__init__()
        self.app = app

    @Slot(result=str)
    def loadData(self) -> str:
        d = self.app.store.load()
        d["target"] = self.app.target_title
        return json.dumps(d)

    @Slot(str, str)
    def save(self, profile_json: str, scripts_json: str) -> None:
        try:
            self.app.store.save(json.loads(profile_json), json.loads(scripts_json))
        except Exception:
            log.exception("save failed")

    @Slot(bool)
    def setPinned(self, pinned: bool) -> None:
        self.app.pinned = pinned

    @Slot()
    def hideWindow(self) -> None:
        self.app.hide_panel()

    @Slot()
    def showMe(self) -> None:
        self.app.show_panel(activate=True)

    @Slot(str, result=str)
    def paste(self, text: str) -> str:
        return json.dumps(self.app.paste_text(text))

    @Slot(str, str, str, str, result=str)
    def openDraft(self, to: str, cc: str, subject: str, body: str) -> str:
        return json.dumps(self.app.open_draft(to, cc, subject, body))


# ---------------------------------------------------------------- application

class PanelApp(QObject):
    hotkeyPressed = Signal()

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.store = core.Store()
        self.settings = self.store.load()["settings"]
        self.pinned = False
        self.last_hwnd = 0
        self.target_title = ""
        self._hotkey_hwnd = 0

        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.view = QWebEngineView()
        self.view.setWindowFlags(flags)
        self.view.setWindowTitle("Script Panel")
        if self.settings["transparent"]:
            self.view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.view.page().setBackgroundColor(Qt.GlobalColor.transparent)
        else:
            self.view.page().setBackgroundColor(QColor("#e4e8f0"))
        self.view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        self.bridge = Bridge(self)
        self.channel = QWebChannel()
        self.channel.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(self.channel)
        self.view.setUrl(QUrl.fromLocalFile(resource("ui", "index.html")))

        self.handle = Handle(self.settings["edge"])
        self.handle.activated.connect(lambda: self.show_panel(activate=False))
        self.place()
        self.handle.show()

        self.hotkeyPressed.connect(self.toggle_from_hotkey)
        self.hotkey = winapi.HotkeyListener(winapi.MOD_CONTROL | winapi.MOD_SHIFT, winapi.VK_SPACE, self._on_hotkey)
        self.hotkey.start()
        self.hotkey.ready.wait(2)

        self.poll = QTimer(self, interval=200)
        self.poll.timeout.connect(self.track_foreground)
        self.poll.start()

        self.build_tray()
        if winapi.IS_WINDOWS and not self.hotkey.ok:
            self.tray.showMessage("Script Panel", "Ctrl+Shift+Space is used by another app. "
                                  "Hover the edge handle to open the panel.", QSystemTrayIcon.MessageIcon.Warning, 6000)

    # -- geometry
    def place(self):
        edge = self.settings["edge"]
        scr = QGuiApplication.primaryScreen()
        full, avail = scr.geometry(), scr.availableGeometry()
        x = full.right() + 1 - PANEL_W if edge == "right" else full.left()
        self.view.setGeometry(QRect(x, avail.top(), PANEL_W, avail.height()))
        self.handle.place(edge)

    # -- show / hide
    def panel_visible(self) -> bool:
        return self.view.isVisible()

    def show_panel(self, activate: bool):
        self.place()
        if not self.panel_visible():
            self.view.show()
        self.handle.hide()
        if activate:
            self.view.raise_()
            self.view.activateWindow()
            winapi.force_foreground(int(self.view.winId()))
        self.bridge.showPanel.emit(activate)

    def hide_panel(self):
        self.view.hide()
        self.handle.show()

    def _on_hotkey(self):  # runs on the hotkey thread
        self._hotkey_hwnd = winapi.foreground_window()
        self.hotkeyPressed.emit()

    def toggle_from_hotkey(self):
        if self.panel_visible():
            self.bridge.closeRequested.emit()
            return
        if self._hotkey_hwnd and self._usable(self._hotkey_hwnd):
            self.set_target(self._hotkey_hwnd)
        self.show_panel(activate=True)

    # -- remember where the user was working
    def _usable(self, hwnd: int) -> bool:
        return (winapi.is_window(hwnd) and winapi.is_visible(hwnd) and winapi.window_pid(hwnd) != OWN_PID
                and winapi.window_class(hwnd) not in IGNORED_CLASSES)

    def set_target(self, hwnd: int):
        self.last_hwnd = hwnd
        title = " ".join(winapi.window_title(hwnd).split())
        if len(title) > 44:
            title = title[:43] + "…"
        if title != self.target_title:
            self.target_title = title
            self.bridge.targetChanged.emit(title)

    def track_foreground(self):
        hwnd = winapi.foreground_window()
        if hwnd and hwnd != self.last_hwnd and self._usable(hwnd):
            self.set_target(hwnd)
        elif self.last_hwnd and not winapi.is_window(self.last_hwnd):
            self.last_hwnd, self.target_title = 0, ""
            self.bridge.targetChanged.emit("")
        elif hwnd == self.last_hwnd and hwnd:
            self.set_target(hwnd)  # the title changes as you switch tabs or documents

    # -- actions
    def paste_text(self, text: str) -> dict:
        hwnd = self.last_hwnd
        if not text:
            return {"ok": False, "error": "Nothing to insert."}
        if not winapi.is_window(hwnd):
            return {"ok": False, "error": "Click where you want to write, then pick the script again."}
        clip = QGuiApplication.clipboard()
        saved = QMimeData()
        old = clip.mimeData()
        if old is not None:
            for fmt in old.formats():
                saved.setData(fmt, old.data(fmt))
        clip.setText(text)
        winapi.force_foreground(hwnd)
        deadline = time.time() + 0.8
        while time.time() < deadline and winapi.foreground_window() != hwnd:
            self.app.processEvents()
            time.sleep(0.03)
        if winapi.foreground_window() != hwnd:
            return {"ok": False, "error": "Couldn’t switch back to your window. The text is copied: press Ctrl+V."}
        time.sleep(0.08)
        winapi.send_ctrl_v()
        QTimer.singleShot(700, lambda: clip.setMimeData(saved))  # give the target time to read the clipboard
        return {"ok": True}

    def open_draft(self, to: str, cc: str, subject: str, body: str) -> dict:
        to_l, cc_l, err = core.validate_recipients(to, cc)
        if err:
            return {"ok": False, "error": err}
        try:
            winapi.create_outlook_draft(to_l, cc_l, subject, body)
            return {"ok": True, "via": "outlook"}
        except Exception:
            log.exception("Outlook COM draft failed, falling back to .eml")
        try:
            path = core.write_draft_file(to_l, cc_l, subject, body)
            if winapi.IS_WINDOWS:
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return {"ok": True, "via": "eml"}
        except Exception:
            log.exception("draft fallback failed")
            return {"ok": False, "error": "Couldn’t open a draft. See the log in %APPDATA%\\ScriptPanel."}

    # -- tray
    def build_tray(self):
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip("Script Panel (Ctrl+Shift+Space)")
        menu = QMenu()
        act_open = QAction("Open panel", menu, triggered=lambda: self.show_panel(activate=True))
        self.act_auto = QAction("Start with Windows", menu, checkable=True, checked=winapi.is_autostart())
        self.act_auto.toggled.connect(self.toggle_autostart)
        self.act_left = QAction("Panel on the left edge", menu, checkable=True, checked=self.settings["edge"] == "left")
        self.act_left.toggled.connect(self.toggle_edge)
        self.act_solid = QAction("Solid background (if the panel looks black)", menu, checkable=True,
                                 checked=not self.settings["transparent"])
        self.act_solid.toggled.connect(self.toggle_solid)
        act_quit = QAction("Quit", menu, triggered=self.quit)
        for a in (act_open, None, self.act_auto, self.act_left, self.act_solid, None, act_quit):
            menu.addAction(a) if a else menu.addSeparator()
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.ActivationReason.Trigger
                                    and self.show_panel(activate=True))
        self._menu = menu
        self.tray.show()

    def toggle_autostart(self, on: bool):
        if getattr(sys, "frozen", False):
            cmd = f'"{sys.executable}"'
        else:
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            cmd = f'"{pyw if os.path.exists(pyw) else sys.executable}" "{os.path.abspath(__file__)}"'
        try:
            winapi.set_autostart(on, cmd)
        except OSError:
            log.exception("autostart failed")
            self.act_auto.blockSignals(True)
            self.act_auto.setChecked(winapi.is_autostart())
            self.act_auto.blockSignals(False)

    def toggle_edge(self, left: bool):
        self.settings["edge"] = "left" if left else "right"
        self.store.save_settings(edge=self.settings["edge"])
        self.place()
        self.bridge.setEdge.emit(self.settings["edge"])

    def toggle_solid(self, solid: bool):
        self.store.save_settings(transparent=not solid)
        self.tray.showMessage("Script Panel", "Restart Script Panel to apply the background change.",
                              QSystemTrayIcon.MessageIcon.Information, 4000)

    def quit(self):
        self.hotkey.stop()
        self.tray.hide()
        self.app.quit()


def main() -> int:
    logging.basicConfig(filename=os.path.join(core.app_dir(), "scriptpanel.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    sys.excepthook = lambda t, v, tb: log.error("Unhandled", exc_info=(t, v, tb))
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(os.path.join(core.app_dir(), "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        return 0  # already running
    panel = PanelApp(app)  # noqa: F841  (kept alive by this reference)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
