import QtQuick
import QtQuick.Controls
import Qt.labs.platform as P
import Qt.labs.folderlistmodel
ApplicationWindow {
  width: 500; height: 500; visible: true
  property string picked: ""
  P.MenuBar { window: parent
    P.Menu { title: "Lab"; objectName: "labMenu"
      P.MenuItem { text: "LabItem"; onTriggered: picked = "LabItem" }
      P.MenuItem { text: "LabCheck"; checkable: true } } }
  ListView { objectName: "files"; anchors.fill: parent; clip: true
    model: FolderListModel { folder: folderUrl; showDirs: false; nameFilters: ["*.txt"] }
    delegate: ItemDelegate { width: ListView.view.width; text: fileName } }
}
