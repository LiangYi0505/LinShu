"""Short input-driven animations. All Tk operations stay on the widget thread."""
from time import perf_counter


def ease(t):
    return t*t*(3-2*t)


class Wheel:
    """One time-based Hermite curve per viewport, not one timer per wheel event."""
    duration = .160

    def __init__(self, widget, move):
        self.widget = widget
        self.move = move
        self.timer = None
        self.reset()
        widget.bind('<Unmap>', self.reset, add='+')
        widget.bind('<Destroy>', self.reset, add='+')

    def reset(self, *_):
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        self.fraction = 0.
        self.velocity = 0.
        self.position = self.target = 0.
        self.shown = 0

    def push(self, delta, low=None, high=None):
        if not delta:
            return
        # Coordinates here are relative to the first event of this gesture.
        # Reverse from the displayed pixel instead of paying off queued travel.
        if (self.target-self.position)*delta < 0:
            self.reset()
        dest = self.target + delta + self.fraction
        self.fraction = 0.
        if low is not None:
            dest = max(self.shown+low, dest)
        if high is not None:
            dest = min(self.shown+high, dest)
        if self.target == dest:
            return
        now = perf_counter()
        if self.timer is not None:
            # High-resolution wheels can deliver several deltas before a frame.
            # Advance the curve before retargeting or a long burst never accelerates.
            self._sample(now)
        self.origin = self.position
        self.target = dest
        span = self.target-self.origin
        if abs(span) < .001:
            self.reset()
            return
        # Clamp endpoint slope to guarantee a monotone path with no overshoot.
        self.slope = max(0., min(3., self.velocity*self.duration/span))
        self.started = now
        if self.timer is None:
            self.timer = self.widget.after(8, self.step)

    def _sample(self, now):
        t = min(1., (now-self.started)/self.duration)
        span = self.target-self.origin
        self.position = self.origin+span*(ease(t)+self.slope*t*(1-t)**2)
        self.velocity = span*(1-t)*(6*t+self.slope*(1-3*t))/self.duration
        return t

    def step(self):
        self.timer = None
        if not self.widget.winfo_ismapped():
            self.reset()
            return
        t = self._sample(perf_counter())
        delta = round(self.position)-self.shown
        self.shown += delta
        if delta and self.move(delta) is False:
            self.reset()
        elif t < 1:
            self.timer = self.widget.after(12, self.step)
        else:
            residue = self.target-self.shown
            self.reset()
            self.fraction = residue


def smooth_text(widget):
    """Keep Text's native pixel scrolling, selection, keys and horizontal wheel."""
    def move(delta):
        widget.yview_scroll(delta, 'pixels')
        lo, hi = widget.yview()
        return lo > 0 if delta < 0 else hi < 1

    wheel = Wheel(widget, move)

    def scroll(event):
        if event.state & 5:  # Shift / Ctrl: leave the platform bindings alone.
            wheel.reset()
            return
        lo, hi = widget.yview()
        if not (lo == 0 and hi == 1):
            wheel.push(-event.delta/3.)
            return 'break'

    widget.bind('<MouseWheel>', scroll, add='+')
    widget.bind('<ButtonPress-1>', wheel.reset, add='+')
    widget.bind('<KeyPress>', wheel.reset, add='+')
    return wheel
