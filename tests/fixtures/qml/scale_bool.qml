import QtQuick 2.15
Item {
    width: 100
    height: 100
    property string lastCall: ""
    function scale(value: bool): bool { return !value; }
}
