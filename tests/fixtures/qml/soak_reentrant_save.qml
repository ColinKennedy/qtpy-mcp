import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    objectName: "documentEditor"
    width: 320
    height: 180

    Dialog {
        id: validation
        title: "Validate document"
        modal: true
        onOpened: controller.markEntered()
    }

    function save() {
        if (controller.begin()) {
            if (controller.nested)
                controller.runModal()
            else
                validation.open()
        }
    }

    function releaseReply() {
        controller.releaseReply()
    }

    function respond(accept: bool) {
        if (!controller.nested)
            validation.close()
        controller.respond(accept)
    }
}
