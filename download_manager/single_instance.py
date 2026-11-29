from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class SingleInstanceGuard(QObject):
    """Own a local server and forward later launches to the primary window."""

    activated = Signal()

    _active: set[str] = set()

    def __init__(self, name: str = "AureliaDownloadManager", parent: QObject | None = None):
        super().__init__(parent)
        self.name = name
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._accept_connections)
        self._connections: set[QLocalSocket] = set()
        self._lock: QLockFile | None = None
        self.is_primary = False

    def acquire(self) -> bool:
        # In-process guard: a second guard in the same process is never primary,
        # even when the OS file lock is not enforced within one process.
        if self.name in SingleInstanceGuard._active:
            self._notify_existing_instance()
            return False

        lock_path = Path(tempfile.gettempdir()) / f"{self.name}.lock"
        lock = QLockFile(str(lock_path))
        if not lock.tryLock(0):
            self._notify_existing_instance()
            return False

        self._lock = lock
        if not self.server.listen(self.name):
            QLocalServer.removeServer(self.name)
            if not self.server.listen(self.name):
                lock.unlock()
                self._lock = None
                return False
        SingleInstanceGuard._active.add(self.name)
        self.is_primary = True
        return True

    def _notify_existing_instance(self) -> None:
        client = QLocalSocket()
        client.connectToServer(self.name)
        if client.waitForConnected(5000):
            client.write(b"activate\n")
            client.flush()
            client.waitForBytesWritten(5000)
            if client.waitForReadyRead(5000):
                client.readAll()
            client.disconnectFromServer()

    def _accept_connections(self) -> None:
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            self._connections.add(client)
            client.readyRead.connect(lambda socket=client: self._read_activation(socket))
            client.disconnected.connect(lambda socket=client: self._discard_connection(socket))
            if client.bytesAvailable() > 0:
                self._read_activation(client)

    def _discard_connection(self, client: QLocalSocket) -> None:
        self._connections.discard(client)
        client.deleteLater()

    def _read_activation(self, client: QLocalSocket) -> None:
        if client.property("activation_processed"):
            return
        payload = client.readAll().data()
        if b"activate" in payload:
            client.setProperty("activation_processed", True)
            self.activated.emit()
            client.write(b"ok\n")
            client.flush()

    def close(self) -> None:
        for client in tuple(self._connections):
            client.readyRead.disconnect()
            client.disconnected.disconnect()
            client.abort()
            client.deleteLater()
        self._connections.clear()
        self.server.close()
        if self.is_primary:
            SingleInstanceGuard._active.discard(self.name)
            QLocalServer.removeServer(self.name)
            self.is_primary = False
        if self._lock is not None:
            self._lock.unlock()
            self._lock = None
