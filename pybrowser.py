#!/usr/bin/env python3
"""
PyBrowser - a Chromium-based desktop browser written in Python (PyQt6 + QtWebEngine).

Format coverage
---------------
* Rendering engine is Chromium (QtWebEngine), so HTML/CSS/JS, SVG, images
  (PNG, JPEG, GIF, WebP, AVIF, BMP, ICO, APNG), fonts (WOFF/WOFF2/TTF/OTF),
  WebAssembly, WebGL, JSON/XML/text viewing and the built-in PDF viewer behave
  as they do in Chrome.
* Media: Chromium plays WebM/VP8/VP9/AV1/Opus/Vorbis/FLAC/WAV/Ogg. The PyPI build
  of QtWebEngine usually ships WITHOUT proprietary codecs (H.264, AAC, HEVC/MP4),
  which Chrome on macOS has. To close that gap, any <video>/<audio> that fails
  to decode, and any media file Chromium can't display, is handed to a native
  player built on QtMultimedia (FFmpeg / AVFoundation backend on macOS), which
  plays MP4, MOV, M4A, MP3, AAC, HEVC, etc.
* Anything else Chromium can't render inline (ZIP, DMG, DOCX, ...) is downloaded
  to ~/Downloads, just like Chrome, and can be opened with the default macOS app.
* Open  pybrowser://formats  (or Help > Format Support) to see a live report of
  every MIME type / codec the engine supports on your machine.

Install & run (macOS):
    python3 -m pip install PyQt6 PyQt6-WebEngine
    python3 pybrowser.py [url]
"""

import os
import sys
import subprocess
from pathlib import Path

# Chromium switches - set before Qt is imported.
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    " ".join([
        "--autoplay-policy=no-user-gesture-required",
        "--enable-gpu-rasterization",
        "--ignore-gpu-blocklist",
        "--enable-features=PlatformHEVCDecoderSupport",
    ]),
)

from PyQt6.QtCore import Qt, QUrl, QStandardPaths, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence, QIcon
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QToolBar, QLineEdit, QFileDialog,
    QMessageBox, QProgressBar, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QSlider, QLabel, QStatusBar,
)
from PyQt6.QtWebEngineCore import (
    QWebEngineProfile, QWebEnginePage, QWebEngineSettings, QWebEngineScript,
    QWebEngineDownloadRequest,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView

try:
    from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PyQt6.QtMultimediaWidgets import QVideoWidget
    HAVE_MULTIMEDIA = True
except ImportError:  # QtMultimedia missing: fall back to the system player
    HAVE_MULTIMEDIA = False

HOME_URL = "https://kloudviz.com"
APP_NAME = "PyBrowser"
NATIVE_PLAY_TAG = "__PYBROWSER_NATIVE_PLAY__:"

MEDIA_EXTS = {
    ".mp4", ".m4v", ".mov", ".mkv", ".avi", ".wmv", ".flv", ".3gp", ".ts",
    ".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".oga", ".opus", ".aiff",
    ".aif", ".caf", ".wma", ".webm", ".mpg", ".mpeg", ".hevc",
}

# Injected into every page: if a <video>/<audio> can't be decoded by the
# engine, ask Python to play it natively.
MEDIA_FALLBACK_JS = r"""
(function () {
  if (window.__pybrowserMediaHook) return;
  window.__pybrowserMediaHook = true;
  function srcOf(el) {
    if (el.currentSrc) return el.currentSrc;
    if (el.src) return el.src;
    var s = el.querySelector('source[src]');
    return s ? s.src : '';
  }
  document.addEventListener('error', function (e) {
    var el = e.target;
    if (el && el.tagName === 'SOURCE') el = el.parentElement;
    if (!el || (el.tagName !== 'VIDEO' && el.tagName !== 'AUDIO')) return;
    var err = el.error;
    // 3 = MEDIA_ERR_DECODE, 4 = MEDIA_ERR_SRC_NOT_SUPPORTED, or a <source> error
    if (err && err.code !== 3 && err.code !== 4) return;
    var url = srcOf(el);
    if (!url || url.startsWith('blob:') || el.__pybrowserHandled) return;
    el.__pybrowserHandled = true;
    console.log('__PYBROWSER_NATIVE_PLAY__:' + url);
  }, true);
})();
"""

FORMATS_PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Format Support</title>
<style>
 body{font:14px -apple-system,BlinkMacSystemFont,sans-serif;margin:32px;color:#222}
 h1{font-size:22px} h2{font-size:16px;margin-top:28px;border-bottom:1px solid #ddd;padding-bottom:4px}
 table{border-collapse:collapse;width:100%;max-width:900px}
 td{padding:4px 8px;border-bottom:1px solid #eee;font-family:ui-monospace,Menlo,monospace;font-size:12.5px}
 .y{color:#0a7d2c;font-weight:600}.m{color:#b26b00;font-weight:600}.n{color:#c0262d;font-weight:600}
 .note{color:#666;max-width:900px}
</style></head><body>
<h1>PyBrowser format support</h1>
<p class="note">Engine: <span id="ua"></span><br>
Formats shown as unsupported in the media tables are still played by PyBrowser's
native player (FFmpeg/AVFoundation) when a page or link uses them.</p>
<h2>Video (HTMLMediaElement.canPlayType)</h2><table id="video"></table>
<h2>Audio (HTMLMediaElement.canPlayType)</h2><table id="audio"></table>
<h2>Media Source Extensions (MediaSource.isTypeSupported)</h2><table id="mse"></table>
<h2>Images (decoded in-engine)</h2><table id="img"></table>
<h2>Documents &amp; other</h2><table id="other"></table>
<script>
document.getElementById('ua').textContent = navigator.userAgent;
const V = ['video/mp4; codecs="avc1.42E01E"','video/mp4; codecs="avc1.640028"','video/mp4; codecs="hvc1.1.6.L93.B0"',
 'video/mp4; codecs="av01.0.05M.08"','video/mp4; codecs="vp09.00.10.08"','video/webm; codecs="vp8"',
 'video/webm; codecs="vp9"','video/webm; codecs="av01.0.05M.08"','video/ogg; codecs="theora"',
 'video/quicktime','video/x-matroska','application/vnd.apple.mpegurl','video/mp2t'];
const A = ['audio/mpeg','audio/mp4; codecs="mp4a.40.2"','audio/aac','audio/flac','audio/wav','audio/ogg; codecs="vorbis"',
 'audio/ogg; codecs="opus"','audio/webm; codecs="opus"','audio/webm; codecs="vorbis"','audio/x-m4a','audio/aiff'];
function cell(ans){return ans==='probably'?'<td class="y">probably</td>':ans==='maybe'?'<td class="m">maybe</td>':'<td class="n">no</td>';}
function bool(b){return b?'<td class="y">yes</td>':'<td class="n">no</td>';}
const v=document.createElement('video'), a=document.createElement('audio');
document.getElementById('video').innerHTML=V.map(t=>`<tr><td>${t}</td>${cell(v.canPlayType(t))}</tr>`).join('');
document.getElementById('audio').innerHTML=A.map(t=>`<tr><td>${t}</td>${cell(a.canPlayType(t))}</tr>`).join('');
const MS=window.MediaSource;
document.getElementById('mse').innerHTML=V.concat(A).map(t=>`<tr><td>${t}</td>${bool(MS&&MS.isTypeSupported(t))}</tr>`).join('');
const IMG={
 'image/png':'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=',
 'image/gif':'R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
 'image/jpeg':'/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=',
 'image/webp':'UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA',
 'image/avif':'AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADybWV0YQAAAAAAAAAoaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAGxpYmF2aWYAAAAADnBpdG0AAAAAAAEAAAAeaWxvYwAAAABEAAABAAEAAAABAAABGgAAAB0AAAAoaWluZgAAAAAAAQAAABppbmZlAgAAAAABAABhdjAxQ29sb3IAAAAAamlwcnAAAABLaXBjbwAAABRpc3BlAAAAAAAAAAIAAAACAAAAEHBpeGkAAAAAAwgICAAAAAxhdjFDgQ0MAAAAABNjb2xybmNseAACAAIAAYAAAAAXaXBtYQAAAAAAAAABAAEEAQKDBAAAACVtZGF0EgAKCBgANogQEAwgMg8f8D///8WfhwB8+ErK42A=',
 'image/bmp':'Qk06AAAAAAAAADYAAAAoAAAAAQAAAAEAAAABABgAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAD/AA==',
 'image/x-icon':'AAABAAEAAQEAAAEAIAAwAAAAFgAAACgAAAABAAAAAgAAAAEAIAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAP//AAAAAA==',
 'image/svg+xml':btoa('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'),
};
const imgT=document.getElementById('img');
for (const [t,b] of Object.entries(IMG)) {
  const row=imgT.insertRow(); row.innerHTML=`<td>${t}</td><td>…</td>`;
  const i=new Image(); i.onload=()=>row.cells[1].outerHTML='<td class="y">yes</td>';
  i.onerror=()=>row.cells[1].outerHTML='<td class="n">no</td>'; i.src=`data:${t};base64,${b}`;
}
const other=[
 ['application/pdf (built-in PDF viewer)', navigator.pdfViewerEnabled],
 ['WebAssembly', typeof WebAssembly==='object'],
 ['WebGL', !!document.createElement('canvas').getContext('webgl')],
 ['WebGL2', !!document.createElement('canvas').getContext('webgl2')],
 ['WebGPU', 'gpu' in navigator],
 ['font/woff2 (FontFace API)', typeof FontFace==='function'],
 ['Encrypted Media (EME)', typeof navigator.requestMediaKeySystemAccess==='function'],
 ['WebCodecs', typeof VideoDecoder==='function'],
];
document.getElementById('other').innerHTML=other.map(([n,b])=>`<tr><td>${n}</td>${bool(b)}</tr>`).join('');
</script></body></html>"""


def downloads_dir() -> Path:
    p = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    return Path(p or Path.home() / "Downloads")


def open_with_system(path: str) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", path])


def is_media(url_or_name: str, mime: str = "") -> bool:
    if mime.startswith(("video/", "audio/")) or mime in ("application/vnd.apple.mpegurl", "application/x-mpegurl"):
        return True
    path = QUrl(url_or_name).path() or url_or_name
    return Path(path.lower()).suffix in MEDIA_EXTS


# --------------------------------------------------------------------------- #
# Native media player (covers H.264/AAC/HEVC/MOV/MKV... on macOS)
# --------------------------------------------------------------------------- #
class NativePlayer(QWidget):
    def __init__(self, url: QUrl):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} Player - {url.fileName() or url.toString()}")
        self.resize(960, 600)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.video = QVideoWidget()
        self.audio = QAudioOutput()
        self.player = QMediaPlayer()
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)

        self.play_btn = QPushButton("Pause")
        self.play_btn.clicked.connect(self.toggle)
        self.pos = QSlider(Qt.Orientation.Horizontal)
        self.pos.sliderMoved.connect(self.player.setPosition)
        self.time = QLabel("0:00 / 0:00")
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(80)
        self.vol.setMaximumWidth(110)
        self.vol.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        self.audio.setVolume(0.8)

        controls = QHBoxLayout()
        for w in (self.play_btn, self.pos, self.time, QLabel("Vol"), self.vol):
            controls.addWidget(w)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.addWidget(self.video, 1)
        layout.addLayout(controls)

        self.player.durationChanged.connect(lambda d: self.pos.setRange(0, d))
        self.player.positionChanged.connect(self._on_pos)
        self.player.errorOccurred.connect(self._on_error)

        self.player.setSource(url)
        self.player.play()

    @staticmethod
    def _fmt(ms: int) -> str:
        s = ms // 1000
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"

    def _on_pos(self, p: int) -> None:
        if not self.pos.isSliderDown():
            self.pos.setValue(p)
        self.time.setText(f"{self._fmt(p)} / {self._fmt(self.player.duration())}")

    def _on_error(self, _err, msg: str) -> None:
        QMessageBox.warning(self, "Playback error", msg or "This media could not be played.")

    def toggle(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.play_btn.setText("Play")
        else:
            self.player.play()
            self.play_btn.setText("Pause")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Space:
            self.toggle()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        self.player.stop()
        super().closeEvent(e)


# --------------------------------------------------------------------------- #
# Web page / view
# --------------------------------------------------------------------------- #
class BrowserPage(QWebEnginePage):
    nativePlayRequested = pyqtSignal(QUrl)

    def __init__(self, profile, window):
        super().__init__(profile, window)
        self._window = window
        self.featurePermissionRequested.connect(self._on_permission)
        self.fullScreenRequested.connect(lambda r: (r.accept(), window.set_fullscreen(r.toggleOn())))

    def javaScriptConsoleMessage(self, level, message, line, source):
        if message.startswith(NATIVE_PLAY_TAG):
            self.nativePlayRequested.emit(QUrl(message[len(NATIVE_PLAY_TAG):]))

    def createWindow(self, _type):  # target=_blank, window.open
        return self._window.add_tab(QUrl()).page()

    def _on_permission(self, origin, feature):
        names = {
            QWebEnginePage.Feature.Geolocation: "your location",
            QWebEnginePage.Feature.MediaAudioCapture: "your microphone",
            QWebEnginePage.Feature.MediaVideoCapture: "your camera",
            QWebEnginePage.Feature.MediaAudioVideoCapture: "your camera and microphone",
            QWebEnginePage.Feature.Notifications: "to show notifications",
            QWebEnginePage.Feature.DesktopVideoCapture: "to record your screen",
            QWebEnginePage.Feature.DesktopAudioVideoCapture: "to record your screen and audio",
            QWebEnginePage.Feature.ClipboardReadWrite: "your clipboard",
        }
        what = names.get(feature, "a browser feature")
        ok = QMessageBox.question(self._window, "Permission request",
                                  f"{origin.host()} wants to use {what}. Allow?") == QMessageBox.StandardButton.Yes
        policy = (QWebEnginePage.PermissionPolicy.PermissionGrantedByUser if ok
                  else QWebEnginePage.PermissionPolicy.PermissionDeniedByUser)
        self.setFeaturePermission(origin, feature, policy)


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class BrowserWindow(QMainWindow):
    def __init__(self, profile: QWebEngineProfile, start_url: str):
        super().__init__()
        self.profile = profile
        self.players = []
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 840)

        self.tabs = QTabWidget(documentMode=True, tabsClosable=True, movable=True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._sync_ui)
        self.setCentralWidget(self.tabs)

        self._build_toolbar()
        self._build_menus()
        self.setStatusBar(QStatusBar())
        self.progress = QProgressBar(maximumWidth=160, textVisible=False)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)

        profile.downloadRequested.connect(self.on_download)
        self.add_tab(QUrl.fromUserInput(start_url))

    # ---- UI ---------------------------------------------------------------
    def _build_toolbar(self):
        tb = QToolBar("Navigation", movable=False)
        self.addToolBar(tb)

        def act(text, slot, shortcut=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(shortcut)
            tb.addAction(a)
            return a

        self.back_act = act("◀", lambda: self.view().back(), QKeySequence.StandardKey.Back)
        self.fwd_act = act("▶", lambda: self.view().forward(), QKeySequence.StandardKey.Forward)
        self.reload_act = act("⟳", lambda: self.view().reload(), QKeySequence.StandardKey.Refresh)
        act("⌂", lambda: self.view().setUrl(QUrl(HOME_URL)))

        self.urlbar = QLineEdit(placeholderText="Search or enter address")
        self.urlbar.returnPressed.connect(self.navigate)
        tb.addWidget(self.urlbar)
        act("+", lambda: self.add_tab(QUrl(HOME_URL)))

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        self._menu_act(f, "New Tab", lambda: (self.add_tab(QUrl(HOME_URL)), self.urlbar.setFocus()), QKeySequence.StandardKey.AddTab)
        self._menu_act(f, "Open File…", self.open_file, QKeySequence.StandardKey.Open)
        self._menu_act(f, "Open Location", lambda: (self.urlbar.setFocus(), self.urlbar.selectAll()), "Ctrl+L")
        self._menu_act(f, "Close Tab", lambda: self.close_tab(self.tabs.currentIndex()), QKeySequence.StandardKey.Close)
        self._menu_act(f, "Save Page As…", lambda: self.view().page().triggerAction(QWebEnginePage.WebAction.SavePage), QKeySequence.StandardKey.Save)
        self._menu_act(f, "Print to PDF…", self.print_pdf, QKeySequence.StandardKey.Print)

        v = mb.addMenu("&View")
        self._menu_act(v, "Zoom In", lambda: self._zoom(0.1), QKeySequence.StandardKey.ZoomIn)
        self._menu_act(v, "Zoom Out", lambda: self._zoom(-0.1), QKeySequence.StandardKey.ZoomOut)
        self._menu_act(v, "Actual Size", lambda: self.view().setZoomFactor(1.0), "Ctrl+0")
        self._menu_act(v, "View Source", lambda: self.add_tab(QUrl("view-source:" + self.view().url().toString())), "Ctrl+Alt+U")
        self._menu_act(v, "Developer Tools", self.devtools, "Ctrl+Alt+I")
        self._menu_act(v, "Find in Page", self.find_in_page, QKeySequence.StandardKey.Find)

        t = mb.addMenu("&Tools")
        self._menu_act(t, "Play Current URL in Native Player", lambda: self.play_native(self.view().url()))
        self._menu_act(t, "Open Downloads Folder", lambda: open_with_system(str(downloads_dir())))

        h = mb.addMenu("&Help")
        self._menu_act(h, "Format Support", self.show_formats)

    def _menu_act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(shortcut)
        menu.addAction(a)
        return a

    # ---- tabs ---------------------------------------------------------------
    def view(self) -> QWebEngineView:
        return self.tabs.currentWidget()

    def add_tab(self, url: QUrl) -> QWebEngineView:
        view = QWebEngineView()
        page = BrowserPage(self.profile, self)
        view.setPage(page)
        page.nativePlayRequested.connect(self.play_native)

        idx = self.tabs.addTab(view, "New Tab")
        self.tabs.setCurrentIndex(idx)

        view.titleChanged.connect(lambda t, v=view: self._set_tab_text(v, t))
        view.iconChanged.connect(lambda i, v=view: self.tabs.setTabIcon(self.tabs.indexOf(v), i))
        view.urlChanged.connect(lambda u, v=view: v is self.view() and self._sync_ui())
        view.loadStarted.connect(lambda v=view: v is self.view() and self.progress.show())
        view.loadProgress.connect(lambda p, v=view: v is self.view() and self.progress.setValue(p))
        view.loadFinished.connect(lambda _ok, v=view: v is self.view() and self.progress.hide())
        page.linkHovered.connect(lambda l: self.statusBar().showMessage(l))

        if not url.isEmpty():
            self.load(view, url)
        return view

    def _set_tab_text(self, view, title):
        i = self.tabs.indexOf(view)
        if i >= 0:
            self.tabs.setTabText(i, (title[:28] + "…") if len(title) > 29 else (title or "New Tab"))
            self.tabs.setTabToolTip(i, title)
        if view is self.view():
            self.setWindowTitle(f"{title} - {APP_NAME}" if title else APP_NAME)

    def close_tab(self, i: int):
        if self.tabs.count() <= 1:
            self.close()
            return
        w = self.tabs.widget(i)
        self.tabs.removeTab(i)
        w.deleteLater()

    def _sync_ui(self, *_):
        v = self.view()
        if not v:
            return
        u = v.url().toString()
        self.urlbar.setText("" if u.startswith("data:") else u)
        self.urlbar.setCursorPosition(0)
        h = v.history()
        self.back_act.setEnabled(h.canGoBack())
        self.fwd_act.setEnabled(h.canGoForward())
        self.setWindowTitle(f"{v.title()} - {APP_NAME}" if v.title() else APP_NAME)

    # ---- navigation ---------------------------------------------------------
    def navigate(self):
        text = self.urlbar.text().strip()
        if not text:
            return
        if text in ("pybrowser://formats", "about:formats"):
            self.show_formats()
            return
        if " " in text or ("." not in text and ":" not in text and text != "localhost"):
            url = QUrl("https://www.google.com/search")
            url.setQuery("q=" + QUrl.toPercentEncoding(text).data().decode())
        else:
            url = QUrl.fromUserInput(text, os.getcwd())
        self.load(self.view(), url)

    def load(self, view, url: QUrl):
        # Media files Chromium may not decode go straight to the native player.
        if url.isLocalFile() and is_media(url.toLocalFile()) and HAVE_MULTIMEDIA:
            self.play_native(url)
            return
        view.setUrl(url)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open File", str(Path.home()))
        if path:
            self.load(self.view(), QUrl.fromLocalFile(path))

    def show_formats(self):
        v = self.add_tab(QUrl())
        v.setHtml(FORMATS_PAGE, QUrl("https://pybrowser.local/formats"))

    # ---- tools --------------------------------------------------------------
    def _zoom(self, delta):
        v = self.view()
        v.setZoomFactor(max(0.25, min(5.0, v.zoomFactor() + delta)))

    def devtools(self):
        dev = QWebEngineView()
        dev.setWindowTitle("Developer Tools")
        dev.resize(1000, 700)
        self.view().page().setDevToolsPage(dev.page())
        dev.show()
        self.players.append(dev)

    def find_in_page(self):
        from PyQt6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, "Find in Page", "Find:")
        if ok:
            self.view().findText(text)

    def print_pdf(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save as PDF", str(downloads_dir() / "page.pdf"), "PDF (*.pdf)")
        if path:
            self.view().page().printToPdf(path)

    def set_fullscreen(self, on: bool):
        self.showFullScreen() if on else self.showNormal()
        self.menuBar().setVisible(not on)
        for tb in self.findChildren(QToolBar):
            tb.setVisible(not on)
        self.tabs.tabBar().setVisible(not on)
        self.statusBar().setVisible(not on)

    def play_native(self, url: QUrl):
        if not HAVE_MULTIMEDIA:
            if url.isLocalFile():
                open_with_system(url.toLocalFile())
            else:
                self.view().setUrl(url)
            return
        p = NativePlayer(url)
        p.show()
        self.players.append(p)
        self.players = [x for x in self.players if x.isVisible()]

    # ---- downloads ----------------------------------------------------------
    def on_download(self, req: QWebEngineDownloadRequest):
        mime = req.mimeType()
        url = req.url()
        # Streamable media Chromium refused to render inline -> play natively.
        if is_media(url.toString(), mime) and HAVE_MULTIMEDIA and url.scheme() in ("http", "https", "file"):
            choice = QMessageBox.question(
                self, "Media file",
                f"{req.downloadFileName()}\n({mime or 'unknown type'})\n\nPlay it now in the built-in player?\n"
                "Choose No to download it instead.")
            if choice == QMessageBox.StandardButton.Yes:
                req.cancel()
                self.play_native(url)
                return

        target = downloads_dir()
        target.mkdir(parents=True, exist_ok=True)
        req.setDownloadDirectory(str(target))
        req.accept()
        self.statusBar().showMessage(f"Downloading {req.downloadFileName()}…")
        req.receivedBytesChanged.connect(lambda r=req: self._dl_progress(r))
        req.isFinishedChanged.connect(lambda r=req: self._dl_done(r))

    def _dl_progress(self, r):
        total = r.totalBytes()
        pct = f"{100 * r.receivedBytes() // total}%" if total > 0 else f"{r.receivedBytes() // 1024} KB"
        self.statusBar().showMessage(f"Downloading {r.downloadFileName()}… {pct}")

    def _dl_done(self, r):
        if r.state() != QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
            self.statusBar().showMessage(f"Download failed: {r.interruptReasonString()}", 6000)
            return
        path = os.path.join(r.downloadDirectory(), r.downloadFileName())
        self.statusBar().showMessage(f"Saved to {path}", 8000)
        if QMessageBox.question(self, "Download complete",
                                f"Saved {r.downloadFileName()} to Downloads.\nOpen it now?") == QMessageBox.StandardButton.Yes:
            open_with_system(path)


# --------------------------------------------------------------------------- #
def build_profile(app) -> QWebEngineProfile:
    profile = QWebEngineProfile("PyBrowserProfile", app)  # persistent cookies/cache/storage
    data = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation) or Path.home() / ".pybrowser")
    profile.setPersistentStoragePath(str(data / "storage"))
    profile.setCachePath(str(data / "cache"))
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
    profile.setSpellCheckEnabled(True)

    # Present as Chrome on macOS so sites serve their full Chrome experience.
    profile.setHttpUserAgent("Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0")
    s = profile.settings()
    A = QWebEngineSettings.WebAttribute
    for attr in (A.PluginsEnabled, A.PdfViewerEnabled, A.JavascriptEnabled, A.JavascriptCanOpenWindows,
                 A.JavascriptCanAccessClipboard, A.JavascriptCanPaste, A.LocalStorageEnabled, A.WebGLEnabled,
                 A.Accelerated2dCanvasEnabled, A.FullScreenSupportEnabled, A.ScreenCaptureEnabled,
                 A.LocalContentCanAccessFileUrls, A.LocalContentCanAccessRemoteUrls, A.ScrollAnimatorEnabled,
                 A.DnsPrefetchEnabled, A.AutoLoadIconsForPage, A.TouchIconsEnabled, A.FocusOnNavigationEnabled,
                 A.AllowWindowActivationFromJavaScript, A.AllowRunningInsecureContent):
        s.setAttribute(attr, True)
    s.setAttribute(A.PlaybackRequiresUserGesture, False)

    script = QWebEngineScript()
    script.setName("pybrowser-media-fallback")
    script.setSourceCode(MEDIA_FALLBACK_JS)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(True)
    profile.scripts().insert(script)
    return profile


def main():
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    profile = build_profile(app)
    start = sys.argv[1] if len(sys.argv) > 1 else HOME_URL
    win = BrowserWindow(profile, start)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
