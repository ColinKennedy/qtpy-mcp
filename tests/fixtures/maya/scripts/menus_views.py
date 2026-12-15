"""Item views, a tab widget and a scene view parented to Maya's main window.

Run through ``MayaApp.run_script``. Selecting a row in the tree selects the Maya node, editing the
table sets the node's translateX; every effect is read back with ``maya.cmds``.
"""

import maya.cmds as cmds
from PySide6 import QtCore, QtGui, QtWidgets

import __main__

NAME = "qtmcpViews"
state = {"list_current": "", "tree_selection": []}
__main__.qtmcp_views_state = state

for old in QtWidgets.QApplication.topLevelWidgets():
    if old.objectName() == NAME:
        old.close()
        old.deleteLater()

main = next(w for w in QtWidgets.QApplication.topLevelWidgets() if w.objectName() == "MayaWindow")
root = QtWidgets.QWidget(main, QtCore.Qt.WindowType.Window)
root.setObjectName(NAME)
root.setWindowTitle("qtmcp views")
layout = QtWidgets.QVBoxLayout(root)

tree = QtWidgets.QTreeWidget()
tree.setObjectName("qtmcpTree")
tree.setHeaderLabels(["Node", "Type"])
tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
for node in cmds.ls(type="transform"):
    if node in ("persp", "top", "front", "side", "bottom", "back", "left"):
        continue
    QtWidgets.QTreeWidgetItem(tree, [node, cmds.nodeType(node)])


def _tree_selected():
    names = [item.text(0) for item in tree.selectedItems()]
    state["tree_selection"] = names
    cmds.select(names, replace=True) if names else cmds.select(clear=True)


tree.itemSelectionChanged.connect(_tree_selected)
layout.addWidget(tree)

model = QtGui.QStandardItemModel(0, 2)
model.setHorizontalHeaderLabels(["Node", "translateX"])
for node in cmds.ls(type="transform"):
    if node in ("persp", "top", "front", "side", "bottom", "back", "left"):
        continue
    model.appendRow(
        [QtGui.QStandardItem(node), QtGui.QStandardItem(str(cmds.getAttr(node + ".translateX")))]
    )


def _table_edited(item):
    if item.column() == 1:
        cmds.setAttr(model.item(item.row(), 0).text() + ".translateX", float(item.text()))


model.itemChanged.connect(_table_edited)
table = QtWidgets.QTableView()
table.setObjectName("qtmcpTable")
table.setModel(model)
layout.addWidget(table)

listw = QtWidgets.QListWidget()
listw.setObjectName("qtmcpListW")
listw.addItems(["alpha", "beta", "gamma"])
listw.currentTextChanged.connect(lambda text: state.update(list_current=text))
layout.addWidget(listw)

tabs = QtWidgets.QTabWidget()
tabs.setObjectName("qtmcpQtTabs")
tabs.addTab(QtWidgets.QLabel("one"), "One")
tabs.addTab(QtWidgets.QLabel("two"), "Two")
layout.addWidget(tabs)

root.resize(480, 700)
root.show()
