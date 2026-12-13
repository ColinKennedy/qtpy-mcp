"""Reusable painted node canvas for the PySide6 soak fixtures."""

from functools import cache

PORTS = ((40, 32), (100, 56))
COLORS = ("#67e8bc", "#f5a351")


@cache
def register_painted_graph() -> None:
    from PySide6.QtCore import Property, QPointF, QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuick import QQuickItem, QQuickPaintedItem

    class PaintedGraph(QQuickPaintedItem):
        portSelected = Signal(int, arguments=["port"])
        portsConnected = Signal()
        edgeVisibleChanged = Signal()

        def __init__(self, parent: QQuickItem | None = None) -> None:
            super().__init__(parent)
            self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
            self._source = -1
            self._connected = False

        @Property(bool, notify=edgeVisibleChanged)
        def edgeVisible(self) -> bool:
            return self._connected

        @edgeVisible.setter
        def edgeVisible(self, visible: bool) -> None:
            if self._connected != visible:
                self._connected = visible
                self.update()
                self.edgeVisibleChanged.emit()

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
                self.portsConnected.emit()
            self._source = -1

    qmlRegisterType(PaintedGraph, "Soak.Graph", 1, 0, "PaintedGraph")
