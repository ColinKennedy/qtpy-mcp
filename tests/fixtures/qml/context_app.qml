import QtQuick
import QtQuick.Window

Window {
    width: 200
    height: 100
    visible: true
    title: Theme.windowTitle
    Component.onCompleted: console.log("title=" + title)
}
