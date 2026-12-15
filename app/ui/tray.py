#!/usr/bin/python
# coding=utf-8
"""System tray controller and QLocalServer single-instance guard."""

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

SINGLE_INSTANCE_KEY = "LangLiveRecorder_Alpha7_Instance"


def _build_tray_icon():
    pix = QPixmap(32, 32)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#1C1C1A"))
    painter.setPen(QColor("#B5B5AD"))
    painter.drawRoundedRect(2, 2, 28, 28, 6, 6)
    painter.setBrush(QColor("#EA580C"))
    painter.setPen(QColor("#EA580C"))
    painter.drawEllipse(10, 10, 12, 12)
    painter.end()
    return QIcon(pix)


def notify_existing_instance(key=SINGLE_INSTANCE_KEY):
    sock = QLocalSocket()
    sock.connectToServer(key)
    if sock.waitForConnected(400):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


class SingleInstanceServer(QObject):
    activate_requested = Signal()

    def __init__(self, key=SINGLE_INSTANCE_KEY, parent=None):
        super().__init__(parent)
        QLocalServer.removeServer(key)
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_conn)
        self.server.listen(key)

    def _on_conn(self):
        sock = self.server.nextPendingConnection()
        if sock:
            sock.waitForReadyRead(200)
            sock.close()
        self.activate_requested.emit()


class SystemTrayController(QObject):
    show_main_requested = Signal()
    toggle_poll_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tray = QSystemTrayIcon(_build_tray_icon(), parent)
        self.tray.setToolTip("LangLiveRecorder Alpha7")

        menu = QMenu()
        act_show = QAction("顯示主視窗", menu)
        act_show.triggered.connect(self.show_main_requested.emit)
        self.act_poll = QAction("暫停自動監控", menu)
        self.act_poll.triggered.connect(self.toggle_poll_requested.emit)
        act_quit = QAction("結束程式", menu)
        act_quit.triggered.connect(self.quit_requested.emit)

        menu.addAction(act_show)
        menu.addAction(self.act_poll)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.show()

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_main_requested.emit()

    def set_polling_paused(self, paused):
        self.act_poll.setText("恢復自動監控" if paused else "暫停自動監控")

    def notify(self, title, message):
        if QSystemTrayIcon.supportsMessages():
            self.tray.showMessage(title, message, QSystemTrayIcon.Information, 3500)
