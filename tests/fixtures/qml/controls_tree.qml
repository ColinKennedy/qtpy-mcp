import QtQuick
import QtQuick.Controls
import QtQml.Models
ApplicationWindow {
  width: 400; height: 400; visible: true
  TreeView { objectName: "tree"; anchors.fill: parent; clip: true
    model: treeModel
    selectionModel: ItemSelectionModel {}
    delegate: TreeViewDelegate { }
  }
}
