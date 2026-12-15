import QtQuick

Item {
    id: root
    width: 320
    height: 144
    property string clickedKey: ""
    property bool armed: false
    property int reused: 0
    ListView {
        objectName: "records"
        anchors.fill: parent
        clip: true
        cacheBuffer: 0
        reuseItems: true
        model: recordModel
        onContentYChanged: {
            if (root.armed) {
                root.armed = false
                Qt.callLater(() => mutation.apply())
            }
        }
        delegate: Text {
            required property string display
            text: display
            width: 320
            height: 24
            ListView.onReused: root.reused++
            MouseArea {
                anchors.fill: parent
                onClicked: root.clickedKey = parent.display
            }
        }
    }
}
