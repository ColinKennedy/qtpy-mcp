"""Show a non-modal dialog with a solid-colour body and a popup menu inside Maya."""

from PySide6 import QtCore, QtWidgets

import __main__

for attr in ("qtmcp_dialog", "qtmcp_menu"):
    old = getattr(__main__, attr, None)
    if old is not None:
        old.close()
        old.deleteLater()

dialog = QtWidgets.QDialog()
dialog.setObjectName("qtmcpDialog")
dialog.setWindowTitle("qtmcp dialog")
dialog.setModal(False)
dialog.setAttribute(QtCore.Qt.WA_StyledBackground, True)
dialog.setStyleSheet("#qtmcpDialog { background: #ff00ff; }")
dialog.setGeometry(400, 300, 220, 140)
dialog.show()
__main__.qtmcp_dialog = dialog

menu = QtWidgets.QMenu()
menu.setObjectName("qtmcpMenu")
for label in ("first entry", "second entry", "third entry"):
    menu.addAction(label)
menu.popup(QtCore.QPoint(700, 400))
__main__.qtmcp_menu = menu
