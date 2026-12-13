import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    objectName: "indicatorWindow"
    width: 300
    height: 180
    visible: true
    Column {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 6
        SpinBox {
            objectName: "lifetimeSpin"
            from: 0; to: 10; value: 2
        }
        TextField {
            objectName: "survivingField"
            width: 240
            text: "still alive"
        }
    }
}
