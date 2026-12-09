// A real ApplicationWindow hosting the animated stress scene, for QQmlApplicationEngine.
import QtQuick
import QtQuick.Controls

ApplicationWindow {
    objectName: "stressEngineWindow"
    width: 820
    height: 660
    visible: true
    title: "stress engine"

    Loader {
        anchors.fill: parent
        source: "stress_animated.qml"
    }
}
