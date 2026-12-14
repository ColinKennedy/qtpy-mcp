import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
ApplicationWindow {
  width: 700; height: 800; visible: true
  property string picked: ""
  menuBar: MenuBar { objectName: "mbar"
    Menu { title: "&File"; objectName: "fileMenu"
      Action { text: "New"; onTriggered: picked = "New" }
      MenuItem { text: "Open"; onTriggered: picked = "Open" }
      MenuItem { text: "Disabled"; enabled: false }
      MenuSeparator {}
      Menu { title: "Recent"; objectName: "recent"; MenuItem { text: "a.txt"; onTriggered: picked = "a.txt" } }
      MenuItem { text: "Check"; checkable: true; checked: false }
    }
    Menu { title: "Edit"; Action { text: "Undo" } }
  }
  header: ToolBar { objectName: "tbar"
    RowLayout { ToolButton { objectName: "tb1"; text: "Save"; onClicked: picked = "Save" }
                ToolButton { objectName: "tb2"; text: "Off"; enabled: false }
                ToolSeparator {}
                ToolButton { objectName: "tb3"; text: "Menu"; onClicked: ctx.popup()
                  Menu { id: ctx; objectName: "ctx"; MenuItem { text: "Ctx1"; onTriggered: picked = "Ctx1" } } } } }
  Column { spacing: 6
    GridView { objectName: "grid"; width: 300; height: 100; cellWidth: 60; cellHeight: 30; clip: true; model: 40
      delegate: ItemDelegate { width: 58; height: 28; text: "g" + index; onClicked: picked = "g" + index } }
    GridView { objectName: "grid0"; width: 300; height: 40; model: 0; delegate: Item {} }
    PathView { objectName: "path"; width: 300; height: 60; model: ["p0","p1","p2","p3"]
      path: Path { startX: 20; startY: 30; PathLine { x: 280; y: 30 } }
      delegate: Label { text: modelData; objectName: "pd" + index } }
    PathView { objectName: "path0"; width: 300; height: 40; model: 0; path: Path { startX: 0; startY: 0; PathLine { x: 10; y: 10 } } delegate: Item {} }
    ToolBar { objectName: "tbar2"; Row { ToolButton { objectName: "tb4"; text: "X"; checkable: true } } }
    Label { objectName: "lbl"; text: "picked=" + picked }
  }
}
