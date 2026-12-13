import QtQuick 2.15

Item {
    width: 320
    height: 180

    Loader {
        id: loader
        active: true
        sourceComponent: Item {
            objectName: "emitter"
            // A Python QObject method shadows this QML signal on the wrapper.
            signal dumpObjectTree(int sequence, string payload)
            function emitBurst(start: int, count: int) {
                for (let i = start; i < start + count; ++i)
                    dumpObjectTree(i, "qml-payload-" + i)
            }
        }
    }

    function unload() {
        loader.active = false
    }
}
