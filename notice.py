"""A small banner over the game saying how far the mods have got. Clicks go through it and it never takes focus."""
import ctypes as C
import ctypes.wintypes as W
import gc
import threading
import time

user = C.WinDLL("user32")
user.GetForegroundWindow.restype = W.HWND
user.GetParent.restype, user.GetParent.argtypes = W.HWND, [W.HWND]
user.GetWindowLongW.argtypes = [W.HWND, C.c_int]
user.SetWindowLongW.argtypes = [W.HWND, C.c_int, C.c_long]
user.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
user.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
user.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
user.IsWindowVisible.argtypes = [W.HWND]
user.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, C.c_void_p]


def game_window(pid):
    """The game's own window, once it is showing."""
    found = []

    @C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def look(window, _):
        owner, name = W.DWORD(), C.create_unicode_buffer(64)
        user.GetWindowThreadProcessId(window, C.byref(owner))
        if owner.value == pid and user.IsWindowVisible(window):
            user.GetClassNameW(window, name, 64)
            if name.value == "UnrealWindow":
                found.append(window)
        return True

    user.EnumWindows(look, 0)
    return found[0] if found else None


def responds(window):
    """Is the game running its own loop, rather than stuck loading something?"""
    return bool(user.SendMessageTimeoutW(window, 0, 0, 0, 0x0002, 100, None))


class Notice:
    def __init__(self, pid):
        self.pid, self.text, self.until, self.done = pid, "", None, False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def say(self, text, seconds=None):
        """Show this; with `seconds`, for that long only."""
        self.until = time.time() + seconds if seconds else None
        self.text = text

    def finish(self):
        """Let a message with a time limit run out, then take the banner away."""
        while self.until and time.time() < self.until and self.thread.is_alive():
            time.sleep(0.2)
        self.done = True
        self.thread.join(2)

    def run(self):
        try:
            import tkinter
            root = tkinter.Tk()
        except Exception:  # no banner is no reason to stop loading mods
            return
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.0)
        label = tkinter.Label(root, font=("Segoe UI", 16, "bold"), fg="#ffe46b", bg="#17161c", padx=24, pady=10)
        label.pack()
        root.update_idletasks()
        handle = user.GetParent(root.winfo_id())
        # layered, click-through, no taskbar button, never activated
        user.SetWindowLongW(handle, -20, user.GetWindowLongW(handle, -20) | 0x80000 | 0x20 | 0x80 | 0x08000000)

        def refresh():
            if self.done:
                return root.destroy()
            window = game_window(self.pid)
            over = bool(window) and user.GetForegroundWindow() == window
            expired = self.until is not None and time.time() > self.until
            if over and self.text and not expired:
                label.config(text=self.text)
                root.update_idletasks()
                box = W.RECT()
                user.GetWindowRect(window, C.byref(box))
                x = (box.left + box.right - label.winfo_reqwidth()) // 2
                root.geometry(f"+{x}+{box.top + 48}")
                root.attributes("-alpha", 0.93)
            else:
                root.attributes("-alpha", 0.0)
            root.after(200, refresh)

        refresh()
        root.mainloop()
        root = label = refresh = None  # Tk must be let go by the thread that made it
        gc.collect()
