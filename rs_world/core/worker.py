# -*- coding: utf-8 -*-
"""Hilo secundario QThread para ejecutar consultas de GEE sin congelar QGIS."""

from typing import Any, Callable, Optional

from qgis.PyQt.QtCore import QThread, pyqtSignal


class GEEWorkerThread(QThread):
    """Ejecuta una función de trabajo en segundo plano emitiendo logs y resultado."""

    log_message = pyqtSignal(str)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        worker_fn: Callable[[Callable[[str], None]], Any],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._worker_fn = worker_fn
        self._canceled = False

    def cancel(self) -> None:
        """Marca la tarea como cancelada; el hilo principal ignorará el resultado tardío."""
        self._canceled = True

    def is_canceled(self) -> bool:
        return self._canceled

    def _emit_log(self, msg: str) -> None:
        if not self._canceled:
            self.log_message.emit(str(msg))

    def run(self) -> None:
        try:
            result = self._worker_fn(self._emit_log)
            if not self._canceled:
                self.succeeded.emit(result)
        except Exception as exc:
            if not self._canceled:
                self.failed.emit(str(exc))
