import QtQuick 2.15
import QtQuick.Window 2.15

Window {
    width: 200
    height: 100
    visible: true
    title: Theme.windowTitle
    Component.onCompleted: console.log("title=" + title)
}
