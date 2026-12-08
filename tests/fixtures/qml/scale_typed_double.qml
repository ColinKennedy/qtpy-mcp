import QtQuick 2.15
Item {
    width: 100
    height: 100
    property string lastCall: ""
    function scale(value: real): real { return value * 1.5; }
}
