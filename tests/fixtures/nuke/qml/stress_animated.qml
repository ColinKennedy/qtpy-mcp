// A QML scene that never stands still, used to look for hard crashes in a host (Nuke) while the
// probe walks, reads, captures and tears it down. Everything animates all the time: infinite
// Number/Sequential/Parallel animations, Behaviors, States + Transitions, a Canvas, particles, a
// layer.enabled item with a MultiEffect and a Qt5Compat blur (both are ShaderEffects), a
// ShaderEffectSource, a Loader swapped on a timer and Repeater/ListView models that churn.
//
// Every interesting item has an objectName so a test can address it.
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Particles
import Qt5Compat.GraphicalEffects

Item {
    id: root
    objectName: "stressRoot"
    width: 800
    height: 640

    property int tick: 0
    property bool stateB: false
    property int churn: 6
    readonly property bool popupVisible: popup.visible
    readonly property bool menuVisible: menu.visible
    readonly property bool comboVisible: combo.popup.visible

    Rectangle {
        objectName: "captureLandmark"
        x: 12; y: 460; width: 64; height: 64
        z: 100
        color: "#ed127a"
    }

    // ---- always-running animations -------------------------------------------------------
    Rectangle {
        id: spinner
        objectName: "spinner"
        x: 20; y: 20; width: 60; height: 60
        color: "tomato"
        NumberAnimation on rotation { from: 0; to: 360; duration: 700; loops: Animation.Infinite }
    }

    Rectangle {
        id: seqBox
        objectName: "seqBox"
        x: 100; y: 20; width: 40; height: 40
        color: "steelblue"
        SequentialAnimation on x {
            loops: Animation.Infinite
            NumberAnimation { to: 300; duration: 400; easing.type: Easing.InOutQuad }
            PauseAnimation { duration: 50 }
            NumberAnimation { to: 100; duration: 400 }
        }
    }

    Rectangle {
        id: parBox
        objectName: "parBox"
        x: 100; y: 70; width: 40; height: 40
        color: "seagreen"
        ParallelAnimation {
            running: true
            loops: Animation.Infinite
            SequentialAnimation {
                NumberAnimation { target: parBox; property: "x"; to: 300; duration: 500 }
                NumberAnimation { target: parBox; property: "x"; to: 100; duration: 500 }
            }
            SequentialAnimation {
                ColorAnimation { target: parBox; property: "color"; to: "gold"; duration: 500 }
                ColorAnimation { target: parBox; property: "color"; to: "seagreen"; duration: 500 }
            }
            SequentialAnimation {
                NumberAnimation { target: parBox; property: "scale"; to: 1.8; duration: 500 }
                NumberAnimation { target: parBox; property: "scale"; to: 1.0; duration: 500 }
            }
        }
    }

    Rectangle {
        id: behaviorBox
        objectName: "behaviorBox"
        x: 20; y: 120; width: 30; height: 30
        color: "orchid"
        Behavior on x { NumberAnimation { duration: 120 } }
        Behavior on opacity { NumberAnimation { duration: 120 } }
    }

    Rectangle {
        id: stateBox
        objectName: "stateBox"
        x: 20; y: 160; width: 40; height: 40
        color: "slategray"
        states: [
            State { name: "a"; when: !root.stateB
                PropertyChanges { target: stateBox; x: 20; color: "slategray" } },
            State { name: "b"; when: root.stateB
                PropertyChanges { target: stateBox; x: 260; color: "crimson" } }
        ]
        transitions: Transition {
            ParallelAnimation {
                NumberAnimation { properties: "x"; duration: 150 }
                ColorAnimation { duration: 150 }
            }
        }
    }

    Timer {
        objectName: "driver"
        interval: 90; running: true; repeat: true
        onTriggered: {
            root.tick += 1
            behaviorBox.x = 20 + (root.tick % 7) * 40
            behaviorBox.opacity = (root.tick % 2) ? 0.3 : 1.0
            root.stateB = (root.tick % 3) === 0
            root.churn = 3 + (root.tick % 9)
            canvas.requestPaint()
            loader.sourceComponent = (root.tick % 2) ? compA : compB
        }
    }

    // ---- Canvas ----------------------------------------------------------------------------
    Canvas {
        id: canvas
        objectName: "canvas"
        x: 360; y: 20; width: 200; height: 120
        onPaint: {
            var c = getContext("2d")
            c.reset()
            c.fillStyle = Qt.hsla((root.tick % 36) / 36, 0.8, 0.5, 1)
            c.fillRect(0, 0, width, height)
            c.strokeStyle = "white"
            c.beginPath()
            c.arc(100, 60, 10 + (root.tick % 40), 0, Math.PI * 2)
            c.stroke()
        }
    }

    // ---- Particles -------------------------------------------------------------------------
    ParticleSystem { id: psys }
    Emitter {
        system: psys
        x: 600; y: 100; width: 10; height: 10
        emitRate: 60; lifeSpan: 800
        velocity: AngleDirection { angle: 270; angleVariation: 60; magnitude: 120 }
    }
    ItemParticle {
        system: psys
        delegate: Rectangle { width: 8; height: 8; radius: 4; color: "yellow" }
    }

    // ---- layer.enabled + effects (ShaderEffect internally) -----------------------------------
    Rectangle {
        id: layered
        objectName: "layered"
        x: 580; y: 20; width: 80; height: 60
        color: "dodgerblue"
        layer.enabled: true
        layer.smooth: true
        layer.effect: MultiEffect { blurEnabled: true; blur: 0.6; blurMax: 24 }
        NumberAnimation on rotation { from: 0; to: 360; duration: 1500; loops: Animation.Infinite }
    }

    Rectangle {
        id: blurSource
        objectName: "blurSource"
        x: 680; y: 20; width: 80; height: 60
        color: "lime"
        NumberAnimation on y { from: 20; to: 100; duration: 600; loops: Animation.Infinite }
    }
    GaussianBlur {
        objectName: "gauss"
        x: 680; y: 150; width: 80; height: 60
        source: blurSource
        radius: 8; samples: 17
    }
    DropShadow {
        objectName: "shadow"
        x: 680; y: 230; width: 80; height: 60
        source: blurSource
        horizontalOffset: 4; verticalOffset: 4; radius: 8; samples: 17; color: "#80000000"
    }

    ShaderEffectSource {
        objectName: "mirror"
        x: 580; y: 150; width: 80; height: 60
        sourceItem: spinner
        live: true
        hideSource: false
    }

    // ---- Loader swapped while animating ------------------------------------------------------
    Component {
        id: compA
        Rectangle {
            objectName: "loadedA"
            width: 120; height: 80; color: "teal"
            Rectangle {
                objectName: "loadedAChild"
                width: 20; height: 20; color: "white"
                SequentialAnimation on x {
                    loops: Animation.Infinite
                    NumberAnimation { to: 100; duration: 300 }
                    NumberAnimation { to: 0; duration: 300 }
                }
            }
            layer.enabled: true
        }
    }
    Component {
        id: compB
        Item {
            objectName: "loadedB"
            width: 120; height: 80
            Repeater {
                model: 4
                Rectangle {
                    objectName: "loadedBItem" + index
                    x: index * 28; width: 24; height: 24; color: "orange"
                    NumberAnimation on y { from: 0; to: 50; duration: 250 + index * 70; loops: Animation.Infinite }
                }
            }
        }
    }
    Loader {
        id: loader
        objectName: "loader"
        x: 360; y: 160
        sourceComponent: compA
    }

    // ---- Repeater / ListView churn ---------------------------------------------------------
    Row {
        x: 20; y: 220
        spacing: 4
        Repeater {
            id: rep
            objectName: "rep"
            model: root.churn
            delegate: Rectangle {
                objectName: "rep_" + index
                width: 24; height: 24; color: Qt.hsla(index / 12, 0.7, 0.5, 1)
                NumberAnimation on opacity { from: 0.2; to: 1; duration: 200; loops: Animation.Infinite }
            }
        }
    }

    ListView {
        id: list
        objectName: "list"
        x: 20; y: 260; width: 200; height: 150
        clip: true
        model: root.churn * 3
        delegate: Rectangle {
            objectName: "li_" + index
            width: list.width; height: 22
            color: index % 2 ? "#334" : "#445"
            Text { anchors.centerIn: parent; text: "row " + index + " t" + root.tick; color: "white" }
            Behavior on width { NumberAnimation { duration: 100 } }
        }
        add: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 120 } }
        remove: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 120 } }
    }

    // ---- Controls: ComboBox, Menu, Popup --------------------------------------------------------
    ComboBox {
        id: combo
        objectName: "combo"
        x: 240; y: 260; width: 160
        model: ["alpha", "beta", "gamma", "delta"]
    }
    Button {
        objectName: "menuButton"
        x: 240; y: 310; text: "Menu"
        onClicked: menu.popup()
        Menu {
            id: menu
            objectName: "menu"
            MenuItem { objectName: "mi1"; text: "one" }
            MenuItem { objectName: "mi2"; text: "two" }
            Menu { title: "sub"; MenuItem { objectName: "mi3"; text: "three" } }
        }
    }
    Button {
        objectName: "popupButton"
        x: 240; y: 350; text: "Popup"
        onClicked: popup.open()
    }
    Popup {
        id: popup
        objectName: "popup"
        x: 300; y: 300; width: 160; height: 100
        modal: false
        enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 150 } }
        exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 150 } }
        Rectangle {
            objectName: "popupBody"
            anchors.fill: parent; color: "#223"
            NumberAnimation on rotation { from: 0; to: 360; duration: 2000; loops: Animation.Infinite }
        }
    }

    Slider { objectName: "slider"; x: 240; y: 400; width: 200; from: 0; to: 100; value: 10 }
    Text { objectName: "tickLabel"; x: 460; y: 400; text: "tick " + root.tick; color: "black" }

    function swapEverything() { loader.sourceComponent = (loader.sourceComponent === compA) ? compB : compA }
    function dismissPopups() {
        popup.close()
        menu.close()
        combo.popup.close()
    }
}
