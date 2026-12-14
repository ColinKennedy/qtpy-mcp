import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    width: 400
    height: 760
    visible: true
    title: "ControlsValues"

    Column {
        spacing: 4
        RangeSlider { objectName: "range"; from: 0; to: 100; first.value: 20; second.value: 80; width: 200 }
        CheckBox { objectName: "tri"; text: "tristate"; tristate: true }
        CheckBox { objectName: "plain"; text: "plain" }
        RadioButton { objectName: "radio"; text: "radio" }
        ComboBox { objectName: "emptyCombo"; model: [] }
        ComboBox { objectName: "editCombo"; editable: true; model: ["a", "b", "c"] }
        TextField { objectName: "limited"; validator: IntValidator { bottom: 0; top: 99 } }
        TextField { objectName: "readonly"; readOnly: true; text: "ro" }
        TextField { objectName: "disabled"; enabled: false; text: "off" }
        TextField { objectName: "plainField"; text: "hello" }
    }
}
