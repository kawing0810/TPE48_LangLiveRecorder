#!/usr/bin/python
# coding=utf-8
"""Single entry point for LangLiveRecorder Alpha7."""

import os
import sys

from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow
from app.ui.theme import BRAUN_QSS
from app.ui.tray import SingleInstanceServer, notify_existing_instance


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(BRAUN_QSS)

    if notify_existing_instance():
        sys.exit(0)

    win = MainWindow(base_dir)
    srv = SingleInstanceServer(parent=win)
    srv.activate_requested.connect(win.bring_to_front)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
