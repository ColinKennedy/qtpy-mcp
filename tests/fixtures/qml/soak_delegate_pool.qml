import QtQuick 2.15

Item {
    id: root
    width: 320
    height: 144
    property int nextBirth: 0
    property int activationCount: 0
    property int activatedKey: -1

    ListView {
        id: records
        objectName: "records"
        anchors.fill: parent
        clip: true
        cacheBuffer: 0
        reuseItems: true
        currentIndex: -1
        model: 10000
        delegate: Item {
            required property int index
            objectName: "record_" + modelKey
            width: records.width
            height: 24
            readonly property int modelKey: index + 10000
            property int birth: 0
            property int pooled: 0
            property int reused: 0

            ListView.onPooled: pooled++
            ListView.onReused: reused++
            Component.onCompleted: birth = ++root.nextBirth

            function activate() {
                root.activatedKey = modelKey
                root.activationCount++
            }
        }
    }

    function scrollTo(row: int) {
        records.positionViewAtIndex(row, ListView.Beginning)
        records.forceLayout()
    }
}
