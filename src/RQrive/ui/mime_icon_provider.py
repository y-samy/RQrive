"""Resolve MIME icons from the active Qt icon theme when available."""

from __future__ import annotations

from PySide6.QtCore import QObject, QMimeDatabase, QSize, Slot, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtQuick import QQuickImageProvider


class MimeIconProvider(QQuickImageProvider):
    """Expose MIME theme icons to QML without adding a third-party icon pack."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.Pixmap)
        self._database = QMimeDatabase()

    def _icon_for(self, mime_name: str) -> QIcon:
        mime = self._database.mimeTypeForName(mime_name)
        if not mime.isValid():
            return QIcon()
        icon = QIcon.fromTheme(mime.iconName())
        if icon.isNull():
            icon = QIcon.fromTheme(mime.genericIconName())
        return icon

    def requestPixmap(self, image_id: str, size: QSize, requested_size: QSize):
        icon = self._icon_for(image_id)
        if icon.isNull():
            # hasIcon() prevents QML from requesting unsupported theme icons;
            # return an empty pixmap if a theme changes between that check and
            # the request, without producing a provider failure.
            pixmap = QPixmap(1, 1)
            pixmap.fill(Qt.transparent)
            return pixmap
        target = requested_size if requested_size.isValid() else QSize(32, 32)
        pixmap = icon.pixmap(target)
        size.setWidth(pixmap.width())
        size.setHeight(pixmap.height())
        return pixmap


class MimeIconLookup(QObject):
    """Let QML skip requests for MIME icons missing from the active theme."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._database = QMimeDatabase()

    @Slot(str, result=bool)
    def hasIcon(self, mime_name: str) -> bool:
        mime = self._database.mimeTypeForName(mime_name)
        if not mime.isValid():
            return False
        return QIcon.hasThemeIcon(mime.iconName()) or QIcon.hasThemeIcon(mime.genericIconName())
