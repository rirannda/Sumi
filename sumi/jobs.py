import multiprocessing as mp
from PySide6.QtCore import QObject, QTimer, Signal
from .compiler import compiler_loop


class RenderQueue(QObject):
    """One in-flight job and one replaceable pending snapshot per view."""
    done = Signal(int, bytes, str, object)

    def __init__(self, parent=None, *, map_source=False):
        super().__init__(parent)
        self.process = None
        self.map_source = map_source
        self.timer = QTimer(self, interval=45)
        self.timer.timeout.connect(self.poll)
        self.serial = 0
        self.pending = None
        self.busy = False

    def submit(self, root, path, source):
        self.serial += 1
        self.pending = (self.serial, root, path, source, self.map_source)
        if not self.busy:
            self.dispatch()
        return self.serial

    def dispatch(self):
        if not self.process:
            ctx = mp.get_context("spawn")
            self.pipe, child = ctx.Pipe()
            self.process = ctx.Process(target=compiler_loop, args=(child,), daemon=True)
            self.process.start()
            child.close()
        self.pipe.send(self.pending)
        self.pending = None
        self.busy = True
        self.timer.start()

    def poll(self):
        try:
            if self.pipe.poll():
                result = self.pipe.recv()
            elif self.process.is_alive():
                return
            else:
                raise EOFError
        except (OSError, EOFError):
            self.stop()
            self.done.emit(self.serial, b"", "コンパイラーが終了しました。再コンパイルしてください。", None)
            return
        self.busy = False
        self.timer.stop()
        if self.pending:
            self.dispatch()
        else:
            self.done.emit(*result)

    def stop(self):
        self.timer.stop()
        if self.process:
            if self.process.is_alive():
                if self.busy:
                    self.process.terminate()
                else:
                    self.pipe.send(None)
                self.process.join(1)
                if self.process.is_alive():
                    self.process.kill()
                    self.process.join()
            self.pipe.close()
            self.process = None
        self.busy = False
        self.pending = None
