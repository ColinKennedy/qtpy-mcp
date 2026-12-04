import QtQuick
import QtQuick.Window

Window {
    id: root
    width: 320
    height: 200
    visible: true
    title: "qml-fixture-engine"
    Component.onCompleted: console.log("engine-loaded style=" + Qt.application.name)

    Text {
        objectName: "greeting"
        anchors.centerIn: parent
        text: "Hello from QML"
    }
}
