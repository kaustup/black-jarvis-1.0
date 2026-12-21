"""J.A.R.V.I.S interface — voice-first operator console (PySide6).

The centrepiece is a sound-reacting orb driven by the live mic level
(your voice) and JARVIS playback level: radial bars, a breathing core
and pulse rings on speech. Transcript and command bar stay quiet below.
Frameless window with drag + size grip; graphite palette, one cyan accent.

Public API used by main.py / actions: JarvisUI(face_path), .run(),
.write_log(), .set_command_handler(), .wait_for_api_key(),
.start_speaking()/.stop_speaking(), .set_user_level(), .speak(),
voice-listener helpers. Thread-safe via a queued Qt signal.
"""
import json
import math
import os
import random
import sys
import threading
import time
from array import array
from pathlib import Path

try:
    import audioop
except ImportError:  # Python 3.13+ removed audioop from stdlib
    audioop = None

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QScrollArea, QSizeGrip, QVBoxLayout, QWidget,
)


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR = get_base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE = CONFIG_DIR / "api_keys.json"

SYSTEM_NAME = "J.A.R.V.I.S"
MODEL_BADGE = "MARK XXX"

# Graphite ramp tinted toward slate blue; cyan is the single accent.
C_BG = "#0b0e13"
C_PANEL = "#10151f"
C_PANEL2 = "#121926"
C_BORDER = "#1c2635"
C_HAIRLINE = "#161e2b"
C_TEXT = "#e6edf7"
C_SECOND = "#9fb0c7"
C_MUTED = "#63738c"
C_ACCENT = "#38bdf8"
C_GREEN = "#34d399"
C_AMBER = "#fbbf24"

FONT = "Segoe UI"
MAX_MESSAGES = 250

APP_QSS = f"""
QMainWindow {{ background: {C_BG}; }}
QWidget {{ font-family: "{FONT}"; font-size: 13px; color: {C_TEXT}; }}
#titleBar {{ background: #0e1219; border-bottom: 1px solid {C_BORDER}; }}
#panel {{ background: {C_PANEL}; border: 1px solid {C_BORDER}; border-radius: 10px; }}
#transcriptPanel {{ background: {C_PANEL}; border: 1px solid {C_BORDER}; border-radius: 10px; }}
QPushButton#winBtn {{ background: transparent; border: none; border-radius: 6px;
    color: {C_SECOND}; padding: 4px 10px; font-size: 12px; }}
QPushButton#winBtn:hover {{ background: #1b2432; color: {C_TEXT}; }}
QPushButton#closeBtn:hover {{ background: #b91c1c; color: #ffffff; }}
QLineEdit#cmdEntry, QLineEdit#keyEntry {{ background: {C_PANEL2}; border: 1px solid #223048;
    border-radius: 8px; padding: 10px 12px; color: {C_TEXT}; }}
QLineEdit#cmdEntry:focus, QLineEdit#keyEntry:focus {{ border: 1px solid {C_ACCENT}; }}
QPushButton#ghostBtn {{ background-color: {C_PANEL2}; border: 1px solid #223048; border-radius: 8px;
    color: {C_SECOND}; padding: 10px 14px; }}
QPushButton#ghostBtn:hover {{ border: 1px solid #33465f; color: {C_TEXT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0px; }}
QScrollBar::handle:vertical {{ background: #26334a; border-radius: 5px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: #33465f; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
#setupCard {{ background: {C_PANEL}; border: 1px solid {C_ACCENT}; border-radius: 12px; }}
QLabel#muted {{ color: {C_MUTED}; }}
QLabel#dim {{ color: {C_SECOND}; }}
"""

SEND_BTN_QSS = (
    "QPushButton { background-color: #e6edf7; color: #0b0e13; border: none; "
    "border-radius: 8px; padding: 10px 20px; font-weight: 600; }"
    "QPushButton:hover { background-color: #ffffff; }"
    "QPushButton:pressed { background-color: #c3cfdf; }"
)


def _rms(data: bytes, width: int = 2) -> float:
    if audioop is not None:
        return audioop.rms(data, width)
    samples = array("h")
    samples.frombytes(data[: len(data) - (len(data) % 2)])
    if not samples:
        return 0.0
    return math.sqrt(sum(int(s) * int(s) for s in samples) / len(samples))


def pcm_level(data: bytes) -> float:
    """0..1 speech level from a PCM16 chunk (used by main.py mic loop)."""
    rms = _rms(data, 2)
    return max(0.0, min(1.0, (rms / 1400.0) ** 0.7))


def _lerp(c1: str, c2: str, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return QColor(*(round(x + (y - x) * t) for x, y in zip(a, b)))


class _Bridge(QObject):
    log_received = Signal(str)


class _TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._drag_pos = None
        self.setObjectName("titleBar")
        self.setFixedHeight(46)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self._window.isMaximized():
            self._drag_pos = event.globalPosition().toPoint() - self._window.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self._window.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def mouseDoubleClickEvent(self, event):
        self._window.toggle_maximize()


class _Orb(QWidget):
    """Sound-reacting orb: radial bars + gradient core + pulse rings.

    Driven by `target` (0..1 combined speech level) set from the UI tick;
    colour mode follows JARVIS speaking (cyan) vs user listening (pale).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.target = 0.0
        self.level = 0.0
        self.speaking = False
        self.user_active = False
        self.phase = 0.0
        self._bars = [0.0] * 72
        self._rings = []  # [radius, alpha]
        self._core_r = 60.0
        self.setMinimumHeight(240)

    def spawn_ring(self):
        if len(self._rings) < 6:
            self._rings.append([self._core_r + 18.0, 0.5])

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        R = min(w, h) / 2 - 10
        if R < 50:
            p.end()
            return
        lvl = self.level

        # Active palette: cyan when JARVIS speaks, pale slate when user speaks.
        if self.speaking:
            hot = ("#bae6fd", "#38bdf8", "#0369a1")
        elif self.user_active:
            hot = ("#e8f1fb", "#9db8d6", "#47607e")
        else:
            hot = ("#33506e", "#1d3a52", "#142636")

        # Outer tick ring
        tick_col = _lerp("#1b2432", "#3b5878", 0.3 + 0.5 * lvl)
        p.setPen(QPen(tick_col, 1))
        for deg in range(0, 360, 3):
            rad = math.radians(deg)
            r1 = R - 1
            r2 = r1 + (7 if deg % 30 == 0 else 3)
            p.drawLine(QPoint(int(cx + r1 * math.cos(rad)), int(cy - r1 * math.sin(rad))),
                       QPoint(int(cx + r2 * math.cos(rad)), int(cy - r2 * math.sin(rad))))

        # Pulse rings (updated in tick)
        for radius, alpha in self._rings:
            col = QColor(C_ACCENT if self.speaking else "#9db8d6")
            col.setAlphaF(max(0.0, min(0.6, alpha)))
            p.setPen(QPen(col, 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPoint(int(cx), int(cy)), int(radius), int(radius))

        # Radial bars
        base_r = R * 0.74
        for i in range(len(self._bars)):
            ang = math.radians(i * 5)
            pat = abs(math.sin(self.phase + i * 0.55)) * abs(math.sin(self.phase * 0.6 + i * 1.7))
            target_len = 2.0 + lvl * (4.0 + 26.0 * pat)
            self._bars[i] += (target_len - self._bars[i]) * 0.35
            blen = self._bars[i]
            col = _lerp("#223048", hot[1], min(1.0, blen / 26.0) * (0.35 + 0.65 * lvl))
            pen = QPen(col, 3)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            x1 = cx + base_r * math.cos(ang)
            y1 = cy - base_r * math.sin(ang)
            x2 = cx + (base_r + blen) * math.cos(ang)
            y2 = cy - (base_r + blen) * math.sin(ang)
            p.drawLine(QPoint(int(x1), int(y1)), QPoint(int(x2), int(y2)))

        # Core
        pulse = 1.0 + 0.055 * lvl * math.sin(self.phase * 2.2) + 0.03 * lvl
        core_r = R * 0.52 * pulse
        self._core_r = core_r
        grad = QRadialGradient(cx, cy, max(4.0, core_r))
        grad.setColorAt(0.0, _lerp(hot[2], hot[0], 0.25 + 0.75 * lvl))
        grad.setColorAt(0.55, _lerp(hot[2], hot[1], 0.35 + 0.65 * lvl))
        grad.setColorAt(1.0, hot[2])
        p.setPen(QPen(QColor(255, 255, 255, 36), 1))
        p.setBrush(grad)
        p.drawEllipse(QPoint(int(cx), int(cy)), int(core_r), int(core_r))

        # Inner highlight
        hr = max(3.0, core_r * 0.16 * (0.6 + 0.4 * lvl))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, int(60 + 120 * lvl)))
        p.drawEllipse(QPoint(int(cx - core_r * 0.22), int(cy - core_r * 0.22)), int(hr), int(hr))
        p.end()


class _LevelBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0
        self.setFixedSize(110, 6)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#223048"))
        p.drawRoundedRect(0, 0, w, h, 3, 3)
        fill = int(w * max(0.0, min(1.0, self.level)))
        if fill > 4:
            p.setBrush(QColor(C_GREEN))
            p.drawRoundedRect(0, 0, fill, h, 3, 3)
        p.end()


class JarvisUI(QMainWindow):
    def __init__(self, face_path=None, size=None):
        app = QApplication.instance() or QApplication([])
        super().__init__()
        self._app = app
        self.bridge = _Bridge()
        self.bridge.log_received.connect(self._append_from_log)

        self.setWindowTitle("J.A.R.V.I.S — MARK XXX")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setStyleSheet(APP_QSS)
        scr = app.primaryScreen()
        geo = scr.availableGeometry() if scr is not None else None
        w, h = 1020, 760
        if geo is not None:
            w = min(w, max(760, geo.width() - 40))
            h = min(h, max(540, geo.height() - 40))
            self.setGeometry(geo.x() + (geo.width() - w) // 2,
                             geo.y() + (geo.height() - h) // 2, w, h)
        else:
            self.resize(w, h)
        self.setMinimumSize(760, 540)
        self.root = self  # backwards-compat alias

        # State driven by main.py (mic level / playback)
        self.speaking = False
        self.user_speaking = False
        self.user_speaking_level = 0.0
        self.ai_level = 0.0
        self.status_text = "INITIALISING"
        self._last_status_key = None
        self._started_at = time.strftime("%H:%M")
        self._tick_count = 0

        # Optional standalone voice listener (Ctrl+L), kept from previous UI
        self._voice_thread = None
        self._voice_stop_event = threading.Event()
        self._voice_on_transcript = None
        self._voice_transcribe_enabled = True
        self._voice_recognizer = "google"
        self._voice_language = "en-US"
        self._voice_threshold_factor = 3.0

        self._command_callback = None
        self._command_send_busy = False

        self._build_ui()

        self._api_key_ready = self._api_keys_exist()
        self.setup_card.setVisible(not self._api_key_ready)
        if self._api_key_ready:
            self.status_text = "ONLINE"
        else:
            self.key_entry.setFocus()

        for seq, fn in (("Ctrl+L", self.toggle_voice), ("Ctrl+K", self.clear_log),
                        ("Ctrl++", lambda: self.adjust_voice_sensitivity(+1)),
                        ("Ctrl+-", lambda: self.adjust_voice_sensitivity(-1))):
            QShortcut(QKeySequence(seq), self, activated=fn)

        self.bridge.log_received.emit("sys: Interface ready.")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    # ------------------------------------------------------------------ build
    def _build_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Title bar
        bar = _TitleBar(self)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(16, 0, 8, 0)
        bl.setSpacing(10)
        title = QLabel(SYSTEM_NAME)
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        bl.addWidget(title)
        badge = QLabel(f"·  {MODEL_BADGE}")
        badge.setObjectName("muted")
        bl.addWidget(badge)
        bl.addStretch(1)
        self.clock_label = QLabel("")
        self.clock_label.setObjectName("muted")
        bl.addWidget(self.clock_label)
        self.min_btn = QPushButton("–")
        self.max_btn = QPushButton("□")
        self.close_btn = QPushButton("✕")
        for b in (self.min_btn, self.max_btn):
            b.setObjectName("winBtn")
            b.setFixedSize(38, 28)
            bl.addWidget(b)
        self.close_btn.setObjectName("winBtn")
        self.close_btn.setFixedSize(38, 28)
        bl.addWidget(self.close_btn)
        self.min_btn.clicked.connect(self.showMinimized)
        self.max_btn.clicked.connect(self.toggle_maximize)
        self.close_btn.clicked.connect(self.close)
        root.addWidget(bar)

        body = QWidget()
        body.setStyleSheet(f"background: {C_BG};")
        bl_body = QVBoxLayout(body)
        bl_body.setContentsMargins(20, 16, 20, 16)
        bl_body.setSpacing(12)
        root.addWidget(body, 1)

        # Status strip
        strip = QFrame()
        strip.setObjectName("panel")
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(16, 10, 16, 10)
        sl.setSpacing(16)
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(f"color: {C_AMBER}; font-size: 10px;")
        self.status_label = QLabel("Initialising")
        self.status_label.setStyleSheet(f"color: {C_TEXT}; font-weight: 600;")
        sl.addWidget(self.status_dot)
        sl.addWidget(self.status_label)
        sl.addWidget(self._vline())
        sess_lbl = QLabel("Session")
        sess_lbl.setObjectName("muted")
        sl.addWidget(sess_lbl)
        sess = QLabel(self._started_at)
        sess.setObjectName("dim")
        sl.addWidget(sess)
        sl.addWidget(self._vline())
        mic_lbl = QLabel("Mic")
        mic_lbl.setObjectName("muted")
        sl.addWidget(mic_lbl)
        self.level_bar = _LevelBar()
        sl.addWidget(self.level_bar)
        sl.addStretch(1)
        model_lbl = QLabel("Live audio · Gemini 2.5")
        model_lbl.setObjectName("muted")
        sl.addWidget(model_lbl)
        bl_body.addWidget(strip)

        # API-key setup card (visible only until a key is saved)
        self.setup_card = QFrame()
        self.setup_card.setObjectName("setupCard")
        sc = QVBoxLayout(self.setup_card)
        sc.setContentsMargins(20, 18, 20, 18)
        sc.setSpacing(10)
        t = QLabel("Initialisation required")
        t.setStyleSheet("font-size: 15px; font-weight: 600;")
        sc.addWidget(t)
        d = QLabel("Enter your Gemini API key to boot J.A.R.V.I.S. It is saved to config\\api_keys.json.")
        d.setObjectName("muted")
        d.setWordWrap(True)
        sc.addWidget(d)
        self.key_entry = QLineEdit()
        self.key_entry.setObjectName("keyEntry")
        self.key_entry.setEchoMode(QLineEdit.Password)
        self.key_entry.setPlaceholderText("Gemini API key")
        sc.addWidget(self.key_entry)
        save_btn = QPushButton("Initialise systems")
        save_btn.setStyleSheet(SEND_BTN_QSS)
        save_btn.setMinimumWidth(160)
        save_btn.clicked.connect(self._save_api_keys)
        sc.addWidget(save_btn)
        self.key_entry.returnPressed.connect(self._save_api_keys)
        bl_body.addWidget(self.setup_card)

        # Orb (voice-first centrepiece)
        self.orb = _Orb()
        bl_body.addWidget(self.orb, 3)
        self.orb_caption = QLabel("Online")
        self.orb_caption.setAlignment(Qt.AlignCenter)
        self.orb_caption.setStyleSheet(f"color: {C_MUTED}; font-size: 12px;")
        bl_body.addWidget(self.orb_caption)

        # Transcript
        panel = QFrame()
        panel.setObjectName("transcriptPanel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("background: transparent;")
        self.transcript = QWidget()
        self.transcript.setStyleSheet("background: transparent;")
        self.transcript_layout = QVBoxLayout(self.transcript)
        self.transcript_layout.setContentsMargins(0, 0, 0, 0)
        self.transcript_layout.setSpacing(0)
        self.transcript_layout.addStretch(1)
        self.scroll.setWidget(self.transcript)
        pl.addWidget(self.scroll)
        bl_body.addWidget(panel, 2)

        # Command bar
        cmd_row = QHBoxLayout()
        cmd_row.setSpacing(10)
        self.cmd_entry = QLineEdit()
        self.cmd_entry.setObjectName("cmdEntry")
        self.cmd_entry.setPlaceholderText("Type a command, or just talk…")
        self.cmd_entry.returnPressed.connect(self._send_command_from_entry)
        cmd_row.addWidget(self.cmd_entry, 1)
        send_btn = QPushButton("Send")
        send_btn.setStyleSheet(SEND_BTN_QSS)
        send_btn.setMinimumWidth(84)
        send_btn.clicked.connect(self._send_command_from_entry)
        cmd_row.addWidget(send_btn)
        self.mic_btn = QPushButton("Mic meter")
        self.mic_btn.setObjectName("ghostBtn")
        self.mic_btn.clicked.connect(self.toggle_voice)
        cmd_row.addWidget(self.mic_btn)
        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("ghostBtn")
        clear_btn.clicked.connect(self.clear_log)
        cmd_row.addWidget(clear_btn)
        grip = QSizeGrip(self)
        grip.setFixedSize(16, 16)
        cmd_row.addWidget(grip)
        bl_body.addLayout(cmd_row)

    def _vline(self):
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet(f"color: {C_BORDER};")
        line.setFixedWidth(1)
        return line

    # --------------------------------------------------------------- window ops
    def toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
            self.max_btn.setText("□")
        else:
            self.showMaximized()
            self.max_btn.setText("❐")

    def closeEvent(self, event):
        self._stop_voice_quiet()
        QApplication.instance().quit()
        super().closeEvent(event)

    def run(self):
        self.show()
        return self._app.exec()

    # -------------------------------------------------------------------- tick
    def _tick(self):
        self._tick_count += 1
        ai_target = 1.0 if self.speaking else 0.0
        self.ai_level += (ai_target - self.ai_level) * (0.25 if self.speaking else 0.08)
        if not self.user_speaking:
            self.user_speaking_level *= 0.9

        level = max(self.ai_level, self.user_speaking_level)
        orb = self.orb
        orb.level += (level - orb.level) * 0.22
        orb.target = level
        orb.speaking = self.speaking
        orb.user_active = self.user_speaking or self.user_speaking_level > 0.04
        if orb.level > 0.02:
            orb.phase += 0.05 + orb.level * 0.22
        # pulse rings while somebody is talking
        rings = []
        for radius, alpha in orb._rings:
            radius += 2.4
            alpha -= 0.012
            if alpha > 0 and radius < min(orb.width(), orb.height()) / 2:
                rings.append([radius, alpha])
        orb._rings = rings
        if orb.level > 0.35 and self._tick_count % 16 == 0:
            orb.spawn_ring()
        orb.repaint()

        self.level_bar.level = self.user_speaking_level
        self.level_bar.repaint()

        if self._tick_count % 30 == 0:
            self.clock_label.setText(time.strftime("%H:%M:%S"))
        self._update_status()

    def _update_status(self):
        if self.speaking:
            text, color, caption = "Speaking", C_ACCENT, "Jarvis is speaking"
        elif self.user_speaking or self.user_speaking_level > 0.04:
            text, color, caption = "Listening", C_GREEN, "Listening to you"
        elif self.status_text == "PROCESSING":
            text, color, caption = "Processing", C_AMBER, "Processing"
        elif self.status_text == "INITIALISING":
            text, color, caption = "Initialising", C_AMBER, "Initialising"
        else:
            text, color, caption = "Online", C_GREEN, "Say something, sir"
        key = (text, color)
        if key != self._last_status_key:
            self._last_status_key = key
            self.status_label.setText(text)
            self.status_dot.setStyleSheet(f"color: {color}; font-size: 10px;")
            self.orb_caption.setText(caption)

    # ------------------------------------------------------------------ log UI
    def _append_from_log(self, text: str):
        low = text.lower()
        if low.startswith("you:"):
            kind, body = "user", text[4:]
            self.status_text = "PROCESSING"
        elif low.startswith("jarvis:"):
            kind, body = "ai", text[7:]
            self.status_text = "ONLINE"
        elif low.startswith("ai:"):
            kind, body = "ai", text[3:]
            self.status_text = "ONLINE"
        elif low.startswith("sys:"):
            kind, body = "sys", text[4:]
        else:
            kind, body = "sys", text

        body = body.strip()
        if not body:
            return
        bar = self.scroll.verticalScrollBar()
        was_bottom = bar.value() >= bar.maximum() - 48

        colors = {"user": C_TEXT, "ai": C_ACCENT, "sys": C_MUTED}
        names = {"user": "You", "ai": "Jarvis", "sys": "System"}
        row = QWidget()
        row.setStyleSheet(f"border-bottom: 1px solid {C_HAIRLINE}; background: transparent;")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(16, 9, 16, 9)
        lay.setSpacing(12)

        tm = QLabel(time.strftime("%H:%M"))
        tm.setObjectName("muted")
        tm.setStyleSheet("font-size: 10px;")
        tm.setFixedWidth(36)
        lay.addWidget(tm, 0, Qt.AlignTop)

        dot = QLabel("●")
        dot.setStyleSheet(f"color: {colors[kind]}; font-size: 8px;")
        dot.setFixedWidth(12)
        lay.addWidget(dot, 0, Qt.AlignTop)

        nm = QLabel(names[kind])
        nm.setStyleSheet(f"color: {colors[kind]}; font-weight: 600; font-size: 12px;")
        nm.setFixedWidth(56)
        lay.addWidget(nm, 0, Qt.AlignTop)

        body_lbl = QLabel(body)
        body_lbl.setWordWrap(True)
        body_lbl.setStyleSheet(f"color: {C_TEXT if kind != 'sys' else C_SECOND}; font-size: 13px;")
        lay.addWidget(body_lbl, 1, Qt.AlignTop)

        idx = self.transcript_layout.count() - 1  # before trailing stretch
        self.transcript_layout.insertWidget(idx, row)

        while self.transcript_layout.count() > MAX_MESSAGES + 1:
            item = self.transcript_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if was_bottom:
            QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    # ------------------------------------------------------------- public API
    def write_log(self, text: str):
        """Thread-safe: any thread may call this."""
        self.bridge.log_received.emit(text)

    def set_command_handler(self, handler):
        self._command_callback = handler

    def _send_command_from_entry(self):
        if self._command_send_busy:
            return
        text = self.cmd_entry.text().strip()
        if not text:
            return
        self._command_send_busy = True
        try:
            self.cmd_entry.clear()
            self.write_log(f"You: {text}")
            if self._command_callback:
                try:
                    self._command_callback(text)
                except Exception as e:
                    self.write_log(f"sys: command handler error: {e}")
        finally:
            self._command_send_busy = False

    def set_user_level(self, level: float):
        """Called from the mic thread in main.py with the live speech level."""
        self.user_speaking_level = max(0.0, min(1.0, float(level)))
        self.user_speaking = self.user_speaking_level > 0.04

    def start_speaking(self):
        self.speaking = True
        self.ai_level = 1.0

    def stop_speaking(self):
        self.speaking = False

    def clear_log(self):
        while self.transcript_layout.count() > 1:
            item = self.transcript_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.write_log("sys: Log cleared.")

    def speak(self, text: str, log: bool = False, blocking: bool = False):
        if not text:
            return

        def worker():
            try:
                import pyttsx3
            except Exception:
                self.start_speaking()
                if log:
                    self.write_log(f"Jarvis: {text}")
                time.sleep(max(0.8, min(8.0, len(text) / 18)))
                self.stop_speaking()
                return
            self.start_speaking()
            if log:
                self.write_log(f"Jarvis: {text}")
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", 175)
                engine.say(text)
                engine.runAndWait()
            except Exception:
                pass
            finally:
                self.stop_speaking()

        if blocking:
            worker()
        else:
            threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------- voice listener
    def toggle_voice(self):
        if self.user_listening():
            self.stop_voice_listening()
        else:
            self.start_voice_listening()
        on = self.user_listening()
        self.mic_btn.setStyleSheet(f"color: {C_GREEN};" if on else "")
        self.mic_btn.setText("Mic meter on" if on else "Mic meter")

    def user_listening(self) -> bool:
        return bool(self._voice_thread and self._voice_thread.is_alive())

    def adjust_voice_sensitivity(self, direction: int):
        step = 0.25
        self._voice_threshold_factor = max(1.5, min(8.0, self._voice_threshold_factor + direction * step))
        self.write_log(f"sys: Voice sensitivity factor set to {self._voice_threshold_factor:.2f}")
        if self.user_listening():
            self.stop_voice_listening()
            self.start_voice_listening()

    def start_voice_listening(self, on_transcript=None, transcription: bool = True,
                              recognizer: str = "google", language: str = "en-US"):
        if self.user_listening():
            return
        self._voice_on_transcript = on_transcript
        self._voice_transcribe_enabled = transcription
        self._voice_recognizer = recognizer
        self._voice_language = language
        self._voice_stop_event.clear()

        def runner():
            try:
                import pyaudio
                import speech_recognition as sr
            except Exception as e:
                self.write_log(f"sys: Voice unavailable: {e}")
                return

            rate, chunk, width = 16000, 1024, 2
            min_chunks = int(0.55 * rate / chunk)
            silence_chunks = int(0.75 * rate / chunk)
            pa = pyaudio.PyAudio()
            stream, frames = None, []
            try:
                stream = pa.open(format=pyaudio.paInt16, channels=1, rate=rate,
                                 input=True, frames_per_buffer=chunk)
                noise = []
                for _ in range(25):
                    if self._voice_stop_event.is_set():
                        break
                    noise.append(_rms(stream.read(chunk, exception_on_overflow=False), width))
                noise_rms = sum(noise) / max(1, len(noise)) if noise else 100.0
                threshold = max(noise_rms * self._voice_threshold_factor, noise_rms + 12.0)
                self.write_log("sys: Voice listener started.")
                silence = 0
                while not self._voice_stop_event.is_set():
                    data = stream.read(chunk, exception_on_overflow=False)
                    rms = _rms(data, width)
                    if rms > threshold:
                        self.set_user_level(pcm_level(data))
                        frames.append(data)
                        silence = 0
                    else:
                        silence += 1
                        if silence >= silence_chunks and len(frames) >= min_chunks:
                            audio_bytes = b"".join(frames)
                            frames, silence = [], 0
                            self.set_user_level(0.0)
                            if not self._voice_transcribe_enabled:
                                continue
                            try:
                                rec = sr.Recognizer()
                                audio_data = sr.AudioData(audio_bytes, rate, width)
                                if self._voice_recognizer == "sphinx":
                                    text = rec.recognize_sphinx(audio_data, language=self._voice_language)
                                else:
                                    text = rec.recognize_google(audio_data, language=self._voice_language)
                                text = (text or "").strip()
                                if text:
                                    if self._voice_on_transcript:
                                        self._voice_on_transcript(text)
                                    else:
                                        self.write_log(f"You: {text}")
                            except Exception:
                                pass
            except Exception as e:
                self.write_log(f"sys: Voice listener error: {e}")
            finally:
                try:
                    if stream is not None:
                        stream.stop_stream()
                        stream.close()
                except Exception:
                    pass
                try:
                    pa.terminate()
                except Exception:
                    pass
                self.write_log("sys: Voice listener stopped.")
                self.set_user_level(0.0)

        self._voice_thread = threading.Thread(target=runner, daemon=True)
        self._voice_thread.start()

    def _stop_voice_quiet(self):
        if self.user_listening():
            self._voice_stop_event.set()
            self.set_user_level(0.0)

    def stop_voice_listening(self):
        if not self.user_listening():
            return
        self._stop_voice_quiet()

    # ------------------------------------------------------------------ setup
    def shutdown(self):
        self._stop_voice_quiet()
        QApplication.instance().quit()

    def _api_keys_exist(self):
        return API_FILE.exists()

    def wait_for_api_key(self):
        while not self._api_key_ready:
            time.sleep(0.05)

    def _save_api_keys(self):
        gemini = self.key_entry.text().strip()
        if not gemini:
            return
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(API_FILE, "w", encoding="utf-8") as f:
            json.dump({"gemini_api_key": gemini}, f, indent=4)
        self.setup_card.setVisible(False)
        self._api_key_ready = True
        self.status_text = "ONLINE"
        self._last_status_key = None
        self.write_log("sys: Systems initialised. JARVIS online.")
