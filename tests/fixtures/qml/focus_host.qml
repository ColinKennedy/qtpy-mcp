import QtQuick 2.15
import QtQuick.Controls 2.15

Rectangle {
    id: root
    width: 320
    height: 120
    color: "#303030"

    TextField {
        id: edit
        objectName: "focusEdit"
        x: 10
        y: 10
        width: 200
    }

    TextField {
        id: other
        objectName: "focusOther"
        x: 10
        y: 60
        width: 200
    }
}
