import QtQuick 2.15

Item {
    width: 200
    height: 100
    objectName: "holder"
    Item {
        objectName: "parent"
        Rectangle { width: 10; height: 10 }
        Rectangle { width: 10; height: 10 }
        Rectangle { width: 10; height: 10 }
    }
    TextInput {
        objectName: "password"
        echoMode: TextInput.Password
        text: "hunter2"
    }
    TextInput {
        objectName: "plain"
        echoMode: TextInput.Normal
        text: "visible"
    }
}
