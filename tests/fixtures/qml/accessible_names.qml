import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    width: 300
    height: 300
    visible: true
    title: "AccessibleNames"

    Column {
        spacing: 4
        Button { objectName: "named"; text: "OK"; Accessible.name: "Save file" }
        Button { objectName: "plain"; text: "Plain" }
        TextField { objectName: "namedField"; Accessible.name: "Your name" }
        TextField { objectName: "bareField" }
        Item { objectName: "bare"; width: 10; height: 10; Accessible.role: Accessible.Button }
    }
}
