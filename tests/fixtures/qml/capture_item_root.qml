import QtQuick 2.15

Rectangle {
    width: 200
    height: 120
    color: "#ffffff"

    Rectangle { objectName: "greenBox"; x: 20; y: 20; width: 60; height: 40; color: "#00ff00" }
    Text { objectName: "caption"; x: 100; y: 30; text: "Caption" }
    Rectangle { objectName: "hidden"; x: 5; y: 5; width: 30; height: 30; visible: false }
}
