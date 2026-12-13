"""Exercise picking and screenshot output in a Python-painted QML node canvas."""

import base64
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe.dragdrop import DragDrop
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]

PORTS = ((40, 32), (100, 56))
COLORS = ("#67e8bc", "#f5a351")


@pytest.fixture(scope="module")
def painted_graph_type(qapp: QtWidgets.QApplication) -> None:
    from PySide6.QtCore import QPointF, QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuick import QQuickItem, QQuickPaintedItem

    class PaintedGraph(QQuickPaintedItem):
        portSelected = Signal(int, arguments=["port"])
        portsConnected = Signal()

        def __init__(self, parent: QQuickItem | None = None) -> None:
            super().__init__(parent)
            self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
            self._source = -1
            self._connected = False

        def paint(self, painter: QPainter) -> None:
            painter.fillRect(self.boundingRect(), QColor("#313a4c"))
            painter.fillRect(QRectF(8, 20, 32, 24), QColor("#52637c"))
            painter.fillRect(QRectF(100, 44, 36, 24), QColor("#52637c"))
            if self._connected:
                painter.setPen(QPen(QColor("#f2dc82"), 2))
                painter.drawLine(QPointF(*PORTS[0]), QPointF(*PORTS[1]))
            painter.setPen(Qt.PenStyle.NoPen)
            for (x, y), color in zip(PORTS, COLORS, strict=True):
                painter.setBrush(QColor(color))
                painter.drawEllipse(QPointF(x, y), 6, 6)

        def _port_at(self, point: QPointF) -> int:
            for index, (x, y) in enumerate(PORTS):
                if (point.x() - x) ** 2 + (point.y() - y) ** 2 <= 36:
                    return index
            return -1

        def mousePressEvent(self, event: QMouseEvent) -> None:
            self._source = self._port_at(event.position())
            event.setAccepted(self._source >= 0)

        def mouseReleaseEvent(self, event: QMouseEvent) -> None:
            destination = self._port_at(event.position())
            if self._source >= 0 and self._source == destination:
                self.portSelected.emit(destination)
            elif self._source == 0 and destination == 1:
                self._connected = True
                self.update()
                self.portsConnected.emit()
            self._source = -1

    qmlRegisterType(PaintedGraph, "Soak.Graph", 1, 0, "PaintedGraph")


def test_painted_node_ports_keep_their_identity_after_viewport_transform(
    qapp: QtWidgets.QApplication, painted_graph_type: None
) -> None:
    view = native("QtQuick").QQuickView()
    source = Path(__file__).resolve().parent / "fixtures" / "qml" / "soak_painted_graph.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source)))
    view.show()
    qapp.processEvents()
    root = view.rootObject()
    assert root is not None, view.errors()
    refs = RefRegistry()
    finder = SemanticFinder(refs)
    actor = Interactor(refs)
    root_ref = refs.register(root)
    window_ref = refs.register(view)
    count = 0
    try:
        assert finder.find(object_name="paintedGraph", min_score=1)["count"] == 1
        assert finder.find(object_name="port0", min_score=1)["count"] == 0
        for x, y, zoom in [(0, 0, 1.0), (-18, 22, 2.0), (80, 14, 0.5)]:
            assert root.setProperty("panX", x)
            assert root.setProperty("panY", y)
            assert root.setProperty("zoom", zoom)
            qapp.processEvents()
            positions = [
                [round(x + local_x * zoom), round(y + local_y * zoom)] for local_x, local_y in PORTS
            ]
            actor.click(root_ref, position=positions[0])
            assert root.property("selectedPort") == 0
            actor.click(root_ref, position=positions[1])
            assert root.property("selectedPort") == 1
            px, py = positions[0]
            actor.click(root_ref, position=[px, py - round(9 * zoom)])
            assert root.property("selectedPort") == 1

            DragDrop(refs).drag(
                {"ref": root_ref, "position": positions[0]},
                target={"ref": root_ref, "position": positions[1]},
            )
            count += 1
            assert root.property("connections") == count

            grab = Screenshotter(refs).screenshot(ref=window_ref)
            image = QtGui.QImage.fromData(base64.b64decode(grab["image"]))
            for (px, py), color in zip(positions, COLORS, strict=True):
                ix = round(px * image.width() / view.width())
                iy = round(py * image.height() / view.height())
                assert image.pixelColor(ix, iy).name() == color
            # The midpoint comes from the known fixture graph, independent of Qt picking.
            mid_x = round((x + 70 * zoom) * image.width() / view.width())
            mid_y = round((y + 44 * zoom) * image.height() / view.height())
            assert "#f2dc82" in {
                image.pixelColor(mid_x + dx, mid_y + dy).name()
                for dx in (-1, 0, 1)
                for dy in (-1, 0, 1)
            }
    finally:
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        refs.clear()
