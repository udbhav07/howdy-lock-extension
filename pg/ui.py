"""Presence Guard app: a sidebar menu of pages. Add a page by writing a QWidget class and listing it in PAGES."""
import ctypes
import getpass
import json
import os
import signal
import sys
import time

from PySide6.QtCore import QEvent, QFileSystemWatcher, QProcess, QSize, Qt, QTimer, QUrl
import shiboken6
from PySide6.QtGui import QColor, QDesktopServices, QImageReader, QKeySequence, QPainter, QPalette, QPixmap, QRegion, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSpinBox,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from pg import store, system

COVER_FOCUS_GRACE_MS = 2000  # the cover must be active this soon after showing, else it was never really in front
THUMB = QSize(104, 78)  # five fit beside each other in the default window
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "presence-guard")
# A full path, so the socket is per user (a bare name would be shared in /tmp).
SOCKET = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", f"presence-guard-ui-{os.getuid()}")


def local_time(epoch):
    return time.strftime("%a %d %b %Y, %H:%M:%S", time.localtime(epoch))


class Switch(QCheckBox):
    """An on/off switch: a QCheckBox (same signals and state) drawn as a sliding toggle with its text on the right."""
    W, H = 40, 22

    def sizeHint(self):
        text = self.fontMetrics().size(0, self.text())
        return QSize(self.W + 8 + text.width(), max(self.H, text.height()) + 4)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        y = (self.height() - self.H) // 2
        on = self.isChecked()
        # Active colours even when disabled: Breeze dark makes the disabled highlight the same as the background.
        track = pal.color(QPalette.Active, QPalette.Highlight) if on else QColor(128, 128, 128)
        if not self.isEnabled():
            track.setAlpha(170)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(0, y, self.W, self.H, self.H / 2, self.H / 2)
        p.setBrush(QColor(255, 255, 255, 255 if self.isEnabled() else 200))
        p.drawEllipse(self.W - self.H + 3 if on else 3, y + 3, self.H - 6, self.H - 6)
        p.setPen(pal.color(QPalette.Disabled if not self.isEnabled() else QPalette.Active, QPalette.WindowText))
        p.drawText(self.rect().adjusted(self.W + 8, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if self.hasFocus():
            p.setPen(pal.highlight().color())
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(0, y, self.W, self.H, self.H / 2, self.H / 2)


def heading(text):
    label = QLabel(text)
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * 1.4)
    font.setBold(True)
    label.setFont(font)
    return label


def thumbnail(path):
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    reader.setScaledSize(reader.size().scaled(THUMB, Qt.KeepAspectRatio))  # decode small: cheap for long histories
    return QPixmap.fromImage(reader.read())


class AttemptCard(QFrame):
    def __init__(self, attempt, on_delete, noun="attempt"):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)
        meta = attempt["meta"]
        top = QHBoxLayout()
        title = QLabel(f"<b>{local_time(attempt['time'])}</b>")
        top.addWidget(title)
        tags = []
        if meta.get("failures", 1) > 1:
            tags.append(f"{meta['failures']} tries")
        if meta.get("source") == "sddm":
            tags.append("Login screen")
        if meta.get("locked"):
            tags.append("Locked")
        if meta.get("probably_you"):
            tags.append("Probably you")
        for tag in tags:
            label = QLabel(tag)
            label.setStyleSheet("border: 1px solid palette(mid); border-radius: 3px; padding: 0 5px;")
            top.addWidget(label)
        top.addStretch()
        delete = QPushButton("Delete")
        delete.setAccessibleName(f"Delete {noun} from {local_time(attempt['time'])}")
        delete.clicked.connect(lambda: on_delete(attempt))
        top.addWidget(delete)

        photos = QHBoxLayout()
        for i, path in enumerate(attempt["photos"], 1):
            button = QToolButton()
            button.setIcon(thumbnail(path))
            button.setIconSize(THUMB)
            button.setAutoRaise(True)
            button.setToolTip("Open full size")
            button.setAccessibleName(f"Photo {i}, open full size")
            button.clicked.connect(lambda _=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(p)))
            photos.addWidget(button)
        if not attempt["photos"]:
            photos.addWidget(QLabel(f"No photos: {meta.get('error') or 'none were saved'}"))
        photos.addStretch()

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(photos)


class AttemptsPage(QWidget):
    title = "Wrong passwords"
    kind = "attempts"
    noun = "attempt"
    empty_text = "No wrong-password attempts."
    since_text = "{n} attempt{s} since your last unlock"

    def __init__(self, since):
        super().__init__()
        self.since = since  # None: full history; otherwise show only attempts newer than this name ("" = all new)
        self.header = heading("")
        self.show_all = QPushButton()
        self.show_all.clicked.connect(self.clear_filter)
        self.list = QVBoxLayout()
        self.list.setAlignment(Qt.AlignTop)
        holder = QWidget()
        holder.setLayout(self.list)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(holder)

        top = QHBoxLayout()
        top.addWidget(self.header)
        top.addStretch()
        top.addWidget(self.show_all)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(scroll)

        # The watcher sees attempts appear or disappear; MainWindow also refreshes on focus for in-place updates.
        self.watcher = QFileSystemWatcher([store.private_dir(store.attempts_dir(self.kind))])
        self.debounce = QTimer(singleShot=True, interval=300, timeout=self.refresh)
        self.watcher.directoryChanged.connect(lambda _: self.debounce.start())
        self.refresh()

    def clear_filter(self):
        self.since = None
        self.refresh()

    def refresh(self):
        everything = store.attempts(self.kind)
        shown = everything if self.since is None else [a for a in everything if store.is_new(a["name"], self.since or None)]
        while self.list.count():
            old = self.list.takeAt(0).widget()
            old.setParent(None)  # off screen now; deleteLater alone leaves it painted until the event loop runs
            old.deleteLater()
        if self.since is None:
            self.header.setText(self.title)
            self.show_all.hide()
        else:
            n = len(shown)
            self.header.setText(self.since_text.format(n=n, s="" if n == 1 else "s"))
            self.show_all.setText(f"Show all ({len(everything)})")
            self.show_all.show()
        for attempt in shown:
            self.list.addWidget(AttemptCard(attempt, self.delete, self.noun))
        if not shown:
            s = store.settings()
            photos_off = not (store.photos_enabled(s) if self.kind == "attempts" else s["camera"])
            empty = QLabel(self.empty_text + ("\nPhotos are off: pick a camera on the Settings page." if photos_off else ""))
            empty.setAlignment(Qt.AlignCenter)
            empty.setEnabled(False)
            self.list.addWidget(empty)

    def delete(self, attempt):
        answer = QMessageBox.question(self, f"Delete {self.noun}",
                                      f"Delete the {self.noun} from {local_time(attempt['time'])} and its photos?")
        if answer == QMessageBox.Yes:
            store.delete_attempt(attempt["path"])
            self.refresh()


class StrangersPage(AttemptsPage):
    title = "Strangers"
    kind = "strangers"
    noun = "record"
    empty_text = "No strangers seen at your screen."
    since_text = "{n} stranger{s} since your last unlock"


SECURE_LABELS = {5: "5 s", 10: "10 s", 30: "30 s", 60: "1 min", 90: "1 min 30 s", 120: "2 min"}


class SettingsPage(QWidget):
    title = "Settings"

    def __init__(self, since=None):
        super().__init__()
        self.enabled = Switch("Take photos on wrong password")
        self.camera = QComboBox()
        self.keep = QSpinBox(minimum=0, maximum=3650, suffix=" days")
        self.keep.setSpecialValueText("keep forever")
        self.camera_note = QLabel("Howdy's IR camera is not listed.")
        self.camera_note.setEnabled(False)
        storage = QLabel(f"Photos are stored in {store.data_dir()} (only you can read them).")
        storage.setWordWrap(True)
        storage.setEnabled(False)

        self.no_autolock = Switch("No auto-lock while someone is in front of the IR camera")
        self.autolock_for = QComboBox()
        self.autolock_for.addItem("Only when you (the owner) are present", "owner")
        self.autolock_for.addItem("When anyone is present", "anyone")

        self.full_secure = Switch("Full secure mode: keep the screen on, cover and lock it only for a stranger")
        self.secure_every = QComboBox()
        for seconds in store.SECURE_INTERVALS:
            self.secure_every.addItem(SECURE_LABELS[seconds], seconds)
        self.secure_note = QLabel("Full secure mode keeps the screen on")
        self.secure_note.setEnabled(False)
        self.password = QLineEdit(echoMode=QLineEdit.Password)
        self.password_set = QPushButton("Set")
        self.password_clear = QPushButton("Clear")
        password_row = QHBoxLayout()
        for widget in (self.password, self.password_set, self.password_clear):
            password_row.addWidget(widget)

        form = QFormLayout()
        form.addRow("Camera for photos", self.camera)  # one camera for wrong passwords and strangers
        form.addRow("", self.camera_note)
        form.addRow(self.full_secure)
        form.addRow("Check every", self.secure_every)
        form.addRow("", self.secure_note)
        form.addRow("Cover password", password_row)
        form.addRow(self.no_autolock)
        form.addRow("Stay unlocked", self.autolock_for)
        form.addRow(self.enabled)
        form.addRow("Delete records older than", self.keep)
        layout = QVBoxLayout(self)
        layout.addWidget(heading("Settings"))
        layout.addLayout(form)
        layout.addWidget(storage)
        layout.addStretch()
        self.refresh()
        self.enabled.toggled.connect(lambda on: store.save_settings({"wrong_password_photos": on}))
        self.camera.currentIndexChanged.connect(self.camera_changed)
        self.keep.valueChanged.connect(lambda days: store.save_settings({"keep_days": days}))
        self.no_autolock.toggled.connect(self.no_autolock_changed)
        self.autolock_for.currentIndexChanged.connect(
            lambda: store.save_settings({"no_autolock_for": self.autolock_for.currentData()}))
        self.full_secure.toggled.connect(self.full_secure_changed)
        self.password_set.clicked.connect(self.set_password)
        self.password_clear.clicked.connect(self.clear_password)
        self.secure_every.currentIndexChanged.connect(
            lambda: store.save_settings({"secure_interval": self.secure_every.currentData()}))

    def set_password(self):
        if self.password.text():
            store.save_settings({"cover_password": store.password_record(self.password.text())})
            self.password.clear()
            self.refresh()

    def clear_password(self):
        store.save_settings({"cover_password": None})
        self.refresh()

    def no_autolock_changed(self, on):
        store.save_settings({"no_autolock": on})
        self.autolock_for.setEnabled(on)

    def full_secure_changed(self, on):
        store.save_settings({"full_secure": on})
        self.apply_secure(on)

    def apply_secure(self, on):
        """Full secure mode owns the screen-on behaviour, so the plain No auto-lock controls step aside."""
        self.no_autolock.setEnabled(not on)
        self.autolock_for.setEnabled(not on and self.no_autolock.isChecked())
        self.secure_note.setVisible(on)

    def refresh(self):
        s = store.settings()
        widgets = (self.enabled, self.camera, self.keep, self.no_autolock, self.autolock_for, self.full_secure,
                   self.secure_every, self.password, self.password_set, self.password_clear)
        for widget in widgets:
            widget.blockSignals(True)
        self.camera.clear()
        self.camera.addItem("Choose a camera…", None)
        for path, label in system.list_cameras():
            self.camera.addItem(label, path)
        if s["camera"] and self.camera.findData(s["camera"]) < 0:
            self.camera.addItem(f"{s['camera']} (not found)", s["camera"])
        self.camera.setCurrentIndex(max(0, self.camera.findData(s["camera"])))
        self.enabled.setChecked(bool(s["wrong_password_photos"]))
        self.enabled.setEnabled(bool(s["camera"]))  # photos stay off until a camera is chosen
        self.keep.setValue(int(s["keep_days"] or 0))
        self.no_autolock.setChecked(bool(s["no_autolock"]))
        self.autolock_for.setCurrentIndex(max(0, self.autolock_for.findData(s["no_autolock_for"])))
        self.full_secure.setChecked(bool(s["full_secure"]))
        self.secure_every.setCurrentIndex(self.secure_every.findData(store.secure_interval(s)))
        self.apply_secure(bool(s["full_secure"]))
        self.password.setPlaceholderText("Password set" if s["cover_password"] else "No password set")
        for widget in widgets:
            widget.blockSignals(False)

    def camera_changed(self):
        camera = self.camera.currentData()
        store.save_settings({"camera": camera})
        self.enabled.setEnabled(bool(camera))


class StatusPage(QWidget):
    title = "Status"

    def __init__(self, since=None):
        super().__init__()
        self.rows = {}
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)  # Breeze keeps labels at their hint: long values were clipped
        for key in ("Service", "Login-screen watcher", "KDE auto-lock", "IR camera (Howdy)", "RGB camera",
                    "Wrong-password photos", "Full secure mode", "Last capture problem"):
            self.rows[key] = QLabel()
            self.rows[key].setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.rows[key].setWordWrap(True)
            form.addRow(key, self.rows[key])
        self.check = QPushButton("Check camera now")
        self.check.clicked.connect(self.run_check)
        self.result = QLabel()
        self.process = QProcess(self)
        self.process.finished.connect(self.check_done)
        row = QHBoxLayout()
        row.addWidget(self.check)
        row.addWidget(self.result)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(heading("Status"))
        layout.addLayout(form)
        layout.addLayout(row)
        layout.addStretch()
        self.refresh()

    def refresh(self):
        s = store.settings()
        lock = system.kde_lock_seconds()
        problems = [a for a in store.attempts() if a["meta"].get("error")]
        note = "held off by full secure mode" if s["full_secure"] else "face check runs 15 s before"
        values = {
            "Service": system.service_active(),
            "Login-screen watcher": system.service_active(f"presence-guard-sddm@{getpass.getuser()}", user=False),
            "KDE auto-lock": f"{lock // 60} min ({note})" if lock else "off",
            "IR camera (Howdy)": system.howdy_device() or "not configured",
            "RGB camera": s["camera"] or "not chosen",
            "Wrong-password photos": "on" if store.photos_enabled(s) else "off",
            "Full secure mode": f"on, every {store.secure_interval(s)} s" if s["full_secure"] else "off",
            "Last capture problem": (f"{problems[0]['meta']['error']} ({local_time(problems[0]['time'])})"
                                     if problems else "none"),
        }
        for key, value in values.items():
            self.rows[key].setText(value)

    def run_check(self):
        self.check.setEnabled(False)
        self.result.setText("Looking…")
        self.process.start(sys.executable, [SCRIPT, "check"])

    def check_done(self):
        output = bytes(self.process.readAllStandardOutput()).decode().strip()
        self.result.setText(output or "check failed (see journal)")
        self.check.setEnabled(True)


PAGES = [AttemptsPage, StrangersPage, StatusPage, SettingsPage]


class MainWindow(QMainWindow):
    def __init__(self, since, kind="attempts"):
        super().__init__()
        self.setWindowTitle("Presence Guard")
        self.menu = QListWidget()
        self.menu.setFixedWidth(170)
        self.pages = QStackedWidget()
        for page in PAGES:
            self.menu.addItem(page.title)
            self.pages.addWidget(page(since if getattr(page, "kind", None) == kind else None))
        self.menu.currentRowChanged.connect(self.show_page)
        self.menu.setCurrentRow(0)
        body = QWidget()
        layout = QHBoxLayout(body)
        layout.addWidget(self.menu)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(body)
        self.resize(900, 600)

    def open_with(self, since, kind="attempts"):
        """Show the window again for a later launch, with that launch's page and --since."""
        cls = next((c for c in PAGES if getattr(c, "kind", None) == kind), AttemptsPage)
        page = self.pages.widget(PAGES.index(cls))
        page.since = since
        self.menu.setCurrentRow(PAGES.index(cls))
        page.refresh()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def show_page(self, row):
        self.pages.setCurrentIndex(row)
        self.pages.currentWidget().refresh()

    def changeEvent(self, event):
        # The folder watcher misses edits inside an attempt (e.g. its failure count); rescan when you come back.
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.pages.currentWidget().refresh()
        super().changeEvent(event)


def main(since=None, page="attempts"):
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Presence Guard")
    app.setDesktopFileName("presence-guard")
    # Already open: hand it our page and --since (JSON keeps None apart from "") and exit.
    other = QLocalSocket()
    other.connectToServer(SOCKET)
    if other.waitForConnected(1000):
        other.write(json.dumps([page, since]).encode() + b"\n")
        other.waitForBytesWritten(1000)
        other.disconnectFromServer()
        return 0
    store.prune()
    window = MainWindow(since, page)
    server = QLocalServer(window)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(SOCKET)  # a socket file left by a crashed instance would block listen()
    if not server.listen(SOCKET):
        print(f"presence-guard: single-instance socket unavailable: {server.errorString()}", file=sys.stderr)

    def receive():
        conn = server.nextPendingConnection()

        def read():
            if conn.canReadLine():
                try:
                    msg = json.loads(bytes(conn.readLine()).decode())
                except ValueError:
                    msg = None
                # anything else is not from us: ignore it
                if isinstance(msg, list) and len(msg) == 2 and msg[0] in ("attempts", "strangers") \
                        and (msg[1] is None or isinstance(msg[1], str)):
                    window.open_with(msg[1], msg[0])
                conn.disconnectFromServer()

        conn.readyRead.connect(read)
        conn.disconnected.connect(conn.deleteLater)
        read()

    server.newConnection.connect(receive)
    window.show()
    if page != "attempts":
        window.open_with(since, page)
    return app.exec()


KWINDOWSYSTEM = "libKF6WindowSystem.so.6"
BLUR_BEHIND = 7  # KWindowEffects::BlurBehind (kwindoweffects.h)
TINT = QColor(0, 0, 0, 1)  # no darkening: KDE's blur alone hides the screen (strength: Desktop Effects > Blur)


def kde_effects():
    """libKF6WindowSystem if KDE's blur is usable here, else None. ctypes: KF6 has no Python bindings."""
    if QApplication.platformName() != "wayland":
        return None
    try:
        lib = ctypes.CDLL(KWINDOWSYSTEM)
        available = lib._ZN14KWindowEffects17isEffectAvailableENS_6EffectE
        available.argtypes, available.restype = [ctypes.c_int], ctypes.c_bool
        lib._ZN14KWindowEffects16enableBlurBehindEP7QWindowbRK7QRegion
    except (OSError, AttributeError):
        return None
    deadline = time.monotonic() + 1  # KWin's blur global arrives a few Wayland round trips after startup
    while not available(BLUR_BEHIND) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return lib if available(BLUR_BEHIND) else None


def blur_behind(window):
    """Ask KDE to blur what is behind `window` (needs its native handle: call after show). False if it can't."""
    lib = kde_effects()
    if not lib or not window.windowHandle():
        return False
    enable = lib._ZN14KWindowEffects16enableBlurBehindEP7QWindowbRK7QRegion
    enable.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_void_p]
    region = QRegion()  # empty = the whole window
    enable(shiboken6.getCppPointer(window.windowHandle())[0], True, shiboken6.getCppPointer(region)[0])
    return True


class CoverWindow(QWidget):
    """Full-screen cover for one monitor: KDE's blur of the screen behind where it can, else solid black.
    Exit code 3 means dismissed; 0 only comes from SIGTERM."""

    def __init__(self, cover, see_through):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.cover = cover
        self.set_see_through(see_through)
        self.setStyleSheet("color: white;")
        self.label = QLabel(alignment=Qt.AlignCenter, wordWrap=True)
        self.label.setStyleSheet("background: rgba(0, 0, 0, 150); border-radius: 18px; padding: 28px 48px;")
        font = self.label.font()
        font.setPointSize(28)
        self.label.setFont(font)
        layout = QVBoxLayout(self)
        layout.addStretch()
        layout.addWidget(self.label, alignment=Qt.AlignCenter)  # a dark box behind the text only: readable on any screen
        self.field = QLineEdit(echoMode=QLineEdit.Password, alignment=Qt.AlignCenter, fixedWidth=360)
        self.field.setStyleSheet("background: #333; color: white; font-size: 20px; padding: 6px;")
        self.field.hide()
        self.field.returnPressed.connect(lambda: cover.submit(self.field.text()))
        layout.addWidget(self.field, alignment=Qt.AlignCenter)
        layout.addStretch()
        shortcut = QShortcut(QKeySequence("Ctrl+Shift+I"), self)
        shortcut.setAutoRepeat(False)
        shortcut.activated.connect(cover.verify)

    def set_see_through(self, on):
        self.tint = TINT if on else QColor("black")
        self.setAttribute(Qt.WA_TranslucentBackground, on)

    def paintEvent(self, event):
        QPainter(self).fillRect(self.rect(), self.tint)

    def closeEvent(self, event):
        self.cover.dismiss()
        super().closeEvent(event)


class Cover:
    """One CoverWindow per screen, a display-only countdown, and the exit rules."""

    def __init__(self, app, seconds=store.COVER_SECONDS, tries=3):
        self.app = app
        self.remaining = seconds
        self.checking = False  # a verify is running (until "Not recognised" is shown)
        self.check_timer = QTimer(app)
        self.check_timer.setSingleShot(True)
        self.check_timer.setInterval(6000)
        self.check_timer.timeout.connect(self.not_recognised)
        self.message_timer = QTimer(app)
        self.message_timer.setSingleShot(True)
        self.message_timer.setInterval(2000)
        self.message_timer.timeout.connect(self.clear_message)
        self.message = None  # a status that replaces the countdown text
        self.password = store.settings()["cover_password"]  # read once, when the cover goes up
        self.tries = tries  # wrong passwords left on this cover
        self.owner = False  # the password was right: the daemon is closing us
        self.was_active = False
        self.terminating = False
        see_through = kde_effects() is not None  # decided before showing: no see-through frame without blur
        self.windows = [CoverWindow(self, see_through) for _ in app.screens()]
        for window, screen in zip(self.windows, app.screens()):
            window.setScreen(screen)
            window.showFullScreen()
            if see_through and not blur_behind(window):
                window.hide()  # blur failed: re-show as solid black (the attribute needs a new native window)
                window.set_see_through(False)
                window.showFullScreen()
        self.render()
        tick = QTimer(app)
        tick.timeout.connect(self.tick)
        tick.start(1000)
        QTimer.singleShot(COVER_FOCUS_GRACE_MS, lambda: self.was_active or self.dismiss())
        app.applicationStateChanged.connect(self.state_changed)

    def render(self):
        text = self.message or ("Locking\u2026" if self.remaining <= 0 else f"Locking in {self.remaining} s")
        for window in self.windows:
            window.label.setText(f"The owner of this laptop is away.\nPlease step back.\n\n{text}")

    def tick(self):
        self.remaining = max(0, self.remaining - 1)
        self.render()

    def state_changed(self, state):
        if state == Qt.ApplicationActive:
            self.was_active = True
        elif self.was_active:
            self.dismiss()

    def dismiss(self):
        if not self.terminating:  # closing windows during a SIGTERM exit must not become exit 3
            self.app.exit(3)

    def terminate(self):
        self.terminating = True
        self.app.exit(0)

    def verify(self):
        self.show_fields()
        if self.owner:
            return
        if not self.checking:
            self.checking = True
            self.message_timer.stop()  # a pending "Not recognised" clear must not wipe the new text
            print("verify", flush=True)
            self.check_timer.start()
        self.message = "Checking\u2026 look at the camera" + (", or type your password" if self.tries and self.password else "")
        self.render()

    def show_fields(self):
        if not (self.password and self.tries and not self.owner):
            return
        for window in self.windows:
            window.field.show()
        active = QApplication.activeWindow()
        (active if active in self.windows else self.windows[0]).field.setFocus()

    def submit(self, text):
        if self.owner or not self.tries or not text:  # a stray Enter isn't a try
            return
        if store.check_password(self.password, text):
            self.owner = True
            print("owner", flush=True)
            self.check_timer.stop()
            self.message_timer.stop()
            self.message = "Welcome back"
            for window in self.windows:
                window.field.setEnabled(False)
            return self.render()
        self.tries -= 1
        print("wrong", flush=True)  # the daemon carries the tries over to a restarted cover
        for window in self.windows:
            window.field.clear()
            window.field.setVisible(self.tries > 0)
        if self.checking:  # the face check is still running: say so, it shows its own result
            self.message = "Wrong password\nStill checking… look at the camera"
        else:
            self.message = "Wrong password"
            self.message_timer.start()
        self.render()

    def not_recognised(self):
        self.checking = False
        self.message = "Not recognised"
        self.render()
        self.message_timer.start()

    def clear_message(self):
        self.message = None
        self.render()


def cover_main(seconds=store.COVER_SECONDS, tries=3):
    """Cover every screen until the daemon sends SIGTERM (exit 0) or the cover is pushed away (exit 3)."""
    app = QApplication(sys.argv[:1])
    cover = Cover(app, seconds, tries)
    signal.signal(signal.SIGTERM, lambda *_: cover.terminate())
    wake = QTimer(app)  # lets Python run its signal handler while Qt's loop is idle
    wake.timeout.connect(lambda: None)
    wake.start(200)
    return app.exec()
