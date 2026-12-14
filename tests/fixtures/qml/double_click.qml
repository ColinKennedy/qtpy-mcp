import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    id: root
    width: 300
    height: 200

    property int clicks: 0
    property int doubleClicks: 0
    property int areaClicks: 0
    property int areaDoubleClicks: 0
    property int presses: 0
    property int releases: 0

    Column {
        spacing: 6

        Button {
            objectName: "dblButton"
            text: "Double me"
            onClicked: root.clicks += 1
            onDoubleClicked: root.doubleClicks += 1
        }

        Rectangle {
            objectName: "dblArea"
            width: 100
            height: 40
            color: "tomato"

            MouseArea {
                anchors.fill: parent
                onPressed: root.presses += 1
                onReleased: root.releases += 1
                onClicked: root.areaClicks += 1
                onDoubleClicked: root.areaDoubleClicks += 1
            }
        }
    }
}
