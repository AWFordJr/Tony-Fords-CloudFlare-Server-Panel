"""Optional tray icon + Windows notifications (pystray). If it isn't available the app still works,
with in-app popups only."""
import threading


class Tray:
    def __init__(self, icon_path, title, on_open, on_quit, extra=()):
        self.icon = None
        self.ok = False
        try:
            import pystray
            from PIL import Image
            img = Image.open(icon_path)
            items = [pystray.MenuItem("Open the Server Panel", lambda *_: on_open(), default=True)]
            for label, fn in extra:
                items.append(pystray.MenuItem(label, lambda *_, f=fn: f()))
            items.append(pystray.MenuItem("Quit (stops sites and the tunnel)", lambda *_: on_quit()))
            menu = pystray.Menu(*items)
            self.icon = pystray.Icon("TonyFordsCFServerPanel", img, title, menu)
            threading.Thread(target=self.icon.run, daemon=True).start()
            self.ok = True
        except Exception:
            self.icon = None

    def notify(self, message, title="Reminder"):
        """Windows toast/balloon from the tray icon. Silent no-op if not available."""
        if self.icon is not None:
            try:
                self.icon.notify(message[:250], title[:60])
                return True
            except Exception:
                return False
        return False

    def stop(self):
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
