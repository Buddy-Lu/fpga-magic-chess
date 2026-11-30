"""USB keyboard and mouse plugged into the PYNQ (through a hub: the board has one USB host port).

Read from /dev/input with the standard library. A thread reads the devices, moves the mouse
pointer on the screen (HdmiOut.pointer) and queues events for whoever calls get():

    ("key", name)    up down left right enter back, or one character a-z 0-9
                     (Enter, keypad Enter and Space are enter; Esc and Backspace are back)
    ("click", x, y)  left button down, screen pixels  ("release", x, y) left button up
    ("rclick", x, y) right button
    ("wheel", d)     d = -1 up, +1 down

Devices are looked for again every 2 s, so they can be plugged in while a program runs.
"""
import os
import queue
import select
import struct
import threading
import time

EVENT = struct.Struct("llHHi")  # struct input_event: time (2 longs), type, code, value
EV_KEY, EV_REL = 1, 2
REL_X, REL_Y, REL_WHEEL = 0, 1, 8
BTN_LEFT, BTN_RIGHT = 0x110, 0x111
EVIOCGRAB = 0x40044590
SPEED = 1.5  # screen pixels per mouse count; raise it if the pointer feels slow

NAMES = {103: "up", 108: "down", 105: "left", 106: "right", 28: "enter", 96: "enter", 57: "enter",
         1: "back", 14: "back"}
for _row, _code in (("1234567890", 2), ("qwertyuiop", 16), ("asdfghjkl", 30), ("zxcvbnm", 44)):
    NAMES.update((_code + i, c) for i, c in enumerate(_row))


def devices():
    """/dev/input/eventN of every keyboard (kbd handler) and mouse (reports relative motion: a REL
    line; the PYNQ kernel has no mousedev, so mice have no mouseN handler), from /proc/bus/input/devices."""
    try:
        with open("/proc/bus/input/devices") as f:
            text = f.read()
    except OSError:
        return []
    out = []
    for block in text.split("\n\n"):
        h = next((l.split("=", 1)[1].split() for l in block.splitlines() if l.startswith("H: Handlers=")), [])
        if "kbd" in h or "\nB: REL=" in "\n" + block:
            out += ["/dev/input/" + x for x in h if x.startswith("event")]
    return out


class Input:
    """Input(screen) starts the reader thread; screen (HdmiOut) gets pointer(x, y), or None."""

    def __init__(self, screen=None, size=(1280, 720), start=True):
        self.q = queue.Queue()
        self.screen, self.size = screen, size
        self.x, self.y = size[0] / 2, size[1] / 2
        self.fds = {}
        if start:
            threading.Thread(target=self._run, daemon=True).start()

    def connected(self):
        return bool(self.fds)

    def get(self, timeout=0):
        """Next event, or None after timeout seconds."""
        try:
            return self.q.get(timeout=timeout) if timeout else self.q.get_nowait()
        except queue.Empty:
            return None

    def pending(self):
        return not self.q.empty()

    def clear(self):
        while self.get():
            pass

    def feed(self, type_, code, value):
        """One input event; True if the pointer moved."""
        if type_ == EV_REL and code in (REL_X, REL_Y):
            i = code - REL_X
            p = min(max((self.x, self.y)[i] + value * SPEED, 0), self.size[i] - 1)
            if i:
                self.y = p
            else:
                self.x = p
            return True
        if type_ == EV_REL and code == REL_WHEEL:
            self.q.put(("wheel", -1 if value > 0 else 1))
        elif type_ == EV_KEY and code == BTN_LEFT and value == 0:
            self.q.put(("release", int(self.x), int(self.y)))
        elif type_ == EV_KEY and value:  # 1 press, 2 auto-repeat
            if code in (BTN_LEFT, BTN_RIGHT):
                if value == 1:
                    self.q.put(("click" if code == BTN_LEFT else "rclick", int(self.x), int(self.y)))
            elif code in NAMES:
                self.q.put(("key", NAMES[code]))
        return False

    def _scan(self):
        import fcntl

        for path in devices():
            if path not in self.fds:
                try:
                    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    continue
                try:  # keys go only to us, not also to a login prompt on the console
                    fcntl.ioctl(fd, EVIOCGRAB, 1)
                except OSError:
                    pass
                self.fds[path] = fd

    def _run(self):
        scan = 0
        while True:
            if time.monotonic() > scan:
                self._scan()
                scan = time.monotonic() + 2
            if not self.fds:
                time.sleep(0.5)
                continue
            moved = False
            ready = select.select(list(self.fds.values()), [], [], 0.5)[0]
            for path, fd in list(self.fds.items()):
                if fd not in ready:
                    continue
                try:
                    data = os.read(fd, EVENT.size * 64)
                except OSError:  # unplugged
                    os.close(fd)
                    del self.fds[path]
                    continue
                for off in range(0, len(data) - EVENT.size + 1, EVENT.size):
                    moved |= self.feed(*EVENT.unpack_from(data, off)[2:])
            if moved and self.screen is not None:
                self.screen.pointer(int(self.x), int(self.y))
