import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    width: 300
    height: 400
    visible: true
    title: "ControlsDialSpin"

    Column {
        spacing: 4
        Dial { objectName: "dial"; from: 0; to: 10; value: 2 }
        Dial { objectName: "hdial"; from: 0; to: 10; value: 2; inputMode: Dial.Horizontal }
        SpinBox { objectName: "wrapSpin"; from: 0; to: 3; value: 3; wrap: true }
        SpinBox { objectName: "fixedSpin"; from: 0; to: 3; value: 3 }
    }
}
