"""Keep Tk cleanup on its owner thread, including cyclic PIL/Tk object graphs."""
import gc,queue,threading
from PIL import ImageTk

_pending=queue.SimpleQueue()
class Photo(ImageTk.PhotoImage):
    def __del__(self):
        if threading.current_thread() is threading.main_thread():
            super().__del__()
        else:
            # The last reference can be dropped before Thread.start() signals ready.
            # Never call Tcl from that thread, not even via Tk.after().
            _pending.put(self)

def drain():
    assert threading.current_thread() is threading.main_thread()
    while True:
        try:photo=_pending.get_nowait()
        except queue.Empty:return
        ImageTk.PhotoImage.__del__(photo)

class TkLifetime:
    """Refcounts remain active; schedule generational cycle collection in Tk."""
    def __init__(self,root):
        self.enabled=gc.isenabled()
        self.round=0
        self.root=root
        gc.disable()
        self.timer=root.after(1200,self.tick)
    def tick(self):
        self.round+=1
        # Occasional full sweeps reclaim retired pages even while in the tray.
        gc.collect(2 if self.round%25==0 else 1 if self.round%4==0 else 0)
        drain()
        self.timer=self.root.after(1200,self.tick)
    def stop(self):
        if self.timer:
            try:self.root.after_cancel(self.timer)
            except Exception:pass
            self.timer=None
        gc.collect()
        drain()
        if self.enabled:gc.enable()
