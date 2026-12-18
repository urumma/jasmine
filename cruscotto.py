#!/usr/bin/env python3
"""Jasmine: lanciatore desktop con il robot a sinistra e due righe di icone a destra.

Le app scelte sono salvate in ~/.config/cruscotto/config.json.
Clic sinistro su un'icona: avvia l'app. Clic destro: cambia o togli.
Clic su un riquadro vuoto (+): scegli un'app.
Trascina il robot per spostare la finestra.
Microfono: attiva l'ascolto, poi di' «Hey Jasmine, apri Brave».
"""

import difflib
import hashlib
import json
import os
import re
import shlex
import subprocess
import time
import sys
import threading
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "libs"))

from PyQt6.QtCore import QMimeData, QPoint, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QAction, QDrag, QColor, QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QPushButton, QToolButton, QVBoxLayout,
    QWidget, QGridLayout, QGraphicsDropShadowEffect, QSystemTrayIcon,
)

QUI = os.path.dirname(os.path.abspath(__file__))
IMMAGINE = os.path.join(QUI, "robot_trasp.png")          # robot senza sfondo bianco
IMMAGINE_PARLA = os.path.join(QUI, "robot_parla.png")    # stesso robot con gli occhi verdi
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "cruscotto")
CONFIG = os.path.join(CONFIG_DIR, "config.json")

MODELLO = os.path.join(QUI, "modello", "vosk-model-small-it-0.22")
RIGHE = 2
COLONNE = 5
SCALA = 0.8  # 1.0 = dimensione originale; 0.8 = il 20% più piccola


def S(n):
    """Misura in pixel ridimensionata con SCALA."""
    return max(1, round(n * SCALA))


ALTEZZA_ROBOT = S(261)
LATO_RIQUADRO = S(76)
LATO_ICONA = S(61)
ACCENTO = "#1f8bff"

STILE = f"""
#pannello {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(22, 34, 58, 140), stop:1 rgba(9, 15, 30, 150));
    border: {S(1)}px solid rgba(130, 180, 255, 150); border-radius: {S(22)}px;
}}
#titolo {{ color: #eaf3ff; font-size: {S(15)}px; font-weight: bold; letter-spacing: {S(6)}px; }}
#voce {{ border: {S(1)}px solid transparent; border-radius: {S(10)}px; padding: {S(3)}px; color: #eaf3ff; font-size: {S(12)}px; }}
#voce:hover {{ background: rgba(255, 255, 255, 38); }}
#voce:checked {{ background: rgba(31, 139, 255, 95); border: {S(1)}px solid {ACCENTO}; }}
#stato {{ color: #9db8dc; font-size: {max(S(12), 11)}px; }}
#chiudi {{ border: none; color: #8fa6c6; font-size: {S(17)}px; padding: {S(2)}px {S(6)}px; border-radius: {S(8)}px; }}
#chiudi:hover {{ color: #ffffff; background: rgba(230, 70, 70, 190); }}
QToolButton#slot {{
    background: rgba(255, 255, 255, 235); border: {S(1)}px solid rgba(255, 255, 255, 120);
    border-radius: {S(14)}px; padding: {S(0)}px; color: #1b2a41; font-size: {S(10)}px; font-weight: bold;
}}
QToolButton#slot:hover {{ border: {S(2)}px solid {ACCENTO}; background: #ffffff; }}
QToolButton#vuoto {{
    background: rgba(255, 255, 255, 14); border: {S(1)}px dashed rgba(190, 215, 255, 110);
    border-radius: {S(14)}px; color: rgba(200, 220, 255, 150); font-size: {S(26)}px;
}}
QToolButton#vuoto:hover {{ border: {S(1)}px dashed {ACCENTO}; background: rgba(31, 139, 255, 50); color: #ffffff; }}
QToolTip {{ background: #101a2e; color: #eaf3ff; border: {S(1)}px solid #3a5f99; padding: {S(4)}px {S(6)}px; }}
"""


def carica_config():
    vuota = [[None] * COLONNE for _ in range(RIGHE)]
    try:
        with open(CONFIG, encoding="utf-8") as f:
            dati = json.load(f)
        slot = dati.get("slot", [])
        for r in range(RIGHE):
            for c in range(COLONNE):
                try:
                    v = slot[r][c]
                except (IndexError, TypeError):
                    v = None
                if isinstance(v, dict) and v.get("exec"):
                    if v.get("radio"):  # vecchio formato: una radio per riquadro -> un solo riquadro «Radio»
                        v = None if any(x and x.get("exec") == "radio" for riga in vuota for x in riga) \
                            else nuovo_riquadro_radio(v.get("name"))
                    vuota[r][c] = v
        return vuota, dati.get("pos"), bool(dati.get("ascolto", False)), bool(dati.get("parla", True))
    except (OSError, ValueError):
        return vuota, None, False, True


def salva_config(slot, pos, ascolto=False, parla=True):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"slot": slot, "pos": pos, "ascolto": ascolto, "parla": parla}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG)


def app_installate():
    """Legge i file .desktop e restituisce [{name, exec, icon}] ordinati per nome."""
    cartelle = ["/usr/share/applications", "/usr/local/share/applications",
                os.path.expanduser("~/.local/share/applications"),
                "/var/lib/flatpak/exports/share/applications",
                os.path.expanduser("~/.local/share/flatpak/exports/share/applications"),
                "/var/lib/snapd/desktop/applications"]
    trovate = {}
    for cartella in cartelle:
        if not os.path.isdir(cartella):
            continue
        for nome_file in os.listdir(cartella):
            if not nome_file.endswith(".desktop"):
                continue
            voce = leggi_desktop(os.path.join(cartella, nome_file))
            if voce:
                trovate[nome_file] = voce
    return sorted(trovate.values(), key=lambda v: v["name"].lower())


def leggi_desktop(percorso):
    dati = {}
    try:
        with open(percorso, encoding="utf-8", errors="replace") as f:
            dentro = False
            for riga in f:
                riga = riga.strip()
                if riga.startswith("["):
                    dentro = riga == "[Desktop Entry]"
                    continue
                if dentro and "=" in riga:
                    k, v = riga.split("=", 1)
                    if k not in dati:  # niente traduzioni: Name[it] ha chiave diversa
                        dati[k] = v
    except OSError:
        return None
    if dati.get("Type") != "Application" or dati.get("NoDisplay") == "true" \
            or dati.get("Hidden") == "true" or not dati.get("Exec") or not dati.get("Name"):
        return None
    return {"name": dati["Name"], "exec": dati["Exec"], "icon": dati.get("Icon", "")}


def icona_da(nome):
    if not nome:
        return QIcon.fromTheme("application-x-executable")
    if os.path.isabs(nome):
        return QIcon(nome)
    ic = QIcon.fromTheme(nome)
    return ic if not ic.isNull() else QIcon.fromTheme("application-x-executable")


def icona_chiara(ic, lato=22):
    """Rifà un'icona monocromatica in bianco-azzurro, per leggerla sul pannello scuro."""
    pm = ic.pixmap(lato, lato)
    if pm.isNull():
        return ic
    p = QPainter(pm)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(pm.rect(), QColor("#eaf3ff"))
    p.end()
    return QIcon(pm)


def avvia(comando):
    # tolgo i segnaposto del formato .desktop (%u, %F ...)
    pulito = re.sub(r"%[a-zA-Z]", "", comando).replace("%%", "%")
    try:
        args = shlex.split(pulito)
        subprocess.Popen(args, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return None
    except (OSError, ValueError) as e:
        return str(e)


def _radio(nome, icona, url, alias=""):
    return {"name": nome, "icon": os.path.join(QUI, icona), "url": url, "alias": alias}


RADIO = [  # per aggiungere una radio basta una riga qui (e un'icona 256x256 nella cartella)
    _radio("Radio Capital", "radio.png",
           "https://streamcdnr8-4c4b867c89244861ac216426883d1ad0.msvdn.net/radiocapital/radiocapital/play1.m3u8",
           "radio capitale|capitale"),
    _radio("Rai Radio 2", "radio_rai2.png", "http://icestreaming.rai.it/2.mp3", "rai radio due|radio due|radio 2"),
    _radio("Radio 105", "radio_105.png", "https://icecast.unitedradio.it/Radio105.mp3",
           "radio centocinque|radio cento cinque|radio 105"),
    _radio("Radio Deejay", "radio_deejay.png",
           "https://4c4b867c89244861ac216426883d1ad0.msvdn.net/radiodeejay/radiodeejay/play1.m3u8",
           "radio dj|radio di dj|radio didgei|radio dei jay|radio deeday"),
    _radio("Radio Monte Carlo", "radio_rmc.png", "http://icecast.unitedradio.it/RMC.mp3",
           "radio montecarlo|monte carlo|rmc|radio emme ci"),
]


PIPER = os.path.join(QUI, "piper", "piper")
VOCE_PIPER = os.path.join(QUI, "piper", "voce", "it_IT-paola-medium.onnx")
VOCE_CACHE = os.path.join(os.path.expanduser("~"), ".cache", "cruscotto", "voce")


def piper_pronto():
    return os.path.isfile(PIPER) and os.path.isfile(VOCE_PIPER)


def wav_di(testo):
    """File .wav con `testo` pronunciato da Piper (voce neurale offline). Le frasi già dette restano in cache."""
    os.makedirs(VOCE_CACHE, exist_ok=True)
    file = os.path.join(VOCE_CACHE, hashlib.sha1(testo.encode()).hexdigest()[:16] + ".wav")
    if os.path.isfile(file):
        return file
    tmp = file + ".tmp.wav"
    try:
        subprocess.run([PIPER, "--model", VOCE_PIPER, "--output_file", tmp], input=testo.encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
                       env={**os.environ, "LD_LIBRARY_PATH": os.path.dirname(PIPER)})
        os.replace(tmp, file)
        return file
    except (OSError, subprocess.SubprocessError):
        return None


def stazione(nome):
    return next((x for x in RADIO if x["name"] == nome), RADIO[0])


def nuovo_riquadro_radio(nome=None):
    return {"name": "Radio", "exec": "radio", "stazione": nome or RADIO[0]["name"]}


def volume_radio(pid, percento):
    """Imposta il volume del flusso audio di VLC (per pid) tramite pactl."""
    try:
        elenco = subprocess.run(["pactl", "list", "sink-inputs"], capture_output=True,
                                text=True, timeout=3, env={**os.environ, "LC_ALL": "C"}).stdout
        for blocco in re.split(r"\n(?=\S)", elenco):  # un blocco per flusso audio (la lingua non conta)
            n = re.match(r"\D*#(\d+)", blocco)
            if n and f'application.process.id = "{pid}"' in blocco:
                subprocess.run(["pactl", "set-sink-input-volume", n.group(1), f"{percento}%"], timeout=3)
    except (OSError, subprocess.SubprocessError):
        pass


def trova_stazione(testo):
    """Nome della stazione che somiglia a quanto sentito («radio due», «radio capital»…), o None."""
    parole = [p for p in re.findall(r"[a-zàèéìòù0-9]+", testo.lower()) if p not in PAROLE_COMANDO]
    frase = " ".join(parole)
    migliore, punti = None, 0.0
    for x in RADIO:
        for nome in [x["name"].lower()] + x["alias"].split("|"):
            p = difflib.SequenceMatcher(None, frase, nome).ratio()
            if p > punti:
                migliore, punti = x["name"], p
    return migliore if punti >= 0.7 else None


PAROLE_STOP = {"spegni", "spegnila", "stop", "basta", "ferma", "fermala", "zitta", "zitto", "silenzio", "chiudi"}
PAROLE_COMANDO = {"metti", "mettimi", "accendi", "fammi", "ascoltare", "sentire", "apri", "avvia", "lancia", "fai", "partire", "parti", "il", "lo", "la", "l", "un", "per", "favore", "su"}


def trova_slot(testo, slot):
    """Dato il testo sentito, restituisce (riga, colonna) dell'app che somiglia di più, o None."""
    parole = [p for p in re.findall(r"[a-zàèéìòù0-9]+", testo.lower()) if p not in PAROLE_COMANDO]
    if not parole:
        return None
    frase = " ".join(parole)
    migliore, punti = None, 0.0
    for r in range(RIGHE):
        for c in range(COLONNE):
            v = slot[r][c]
            if not v:
                continue
            nome = " ".join(re.findall(r"[a-zàèéìòù0-9]+", v["name"].lower()))
            if not nome:
                continue
            p = difflib.SequenceMatcher(None, frase, nome).ratio()
            for parola in nome.split():
                if len(parola) >= 3:
                    for udita in parole:
                        p = max(p, difflib.SequenceMatcher(None, udita, parola).ratio() * 0.95)
            for alias in (v.get("alias") or "").lower().split("|"):
                if alias:
                    p = max(p, difflib.SequenceMatcher(None, frase, alias).ratio())
            if p > punti:
                migliore, punti = (r, c), p
    return migliore if punti >= 0.6 else None


HEY = {"hey", "ehi", "ei", "hei", "ey", "ehy", "eh", "hai", "ai", "ahi", "ay"}
JASMINE = ["jasmine", "giasmin", "iasmin", "yasmin", "gasmin", "asmin", "giasmine", "jasmin"]


def _somiglia(parola):
    return max(difflib.SequenceMatcher(None, parola, j).ratio() for j in JASMINE)


def cerca_sveglia(testo):
    """Se nel testo c'è «hey Jasmine» restituisce il resto della frase (anche vuoto), altrimenti None."""
    t = re.findall(r"[a-zàèéìòù]+", testo.lower())
    migliore = None
    for i in range(len(t)):
        if t[i] in HEY:
            continue
        for n in (1, 2, 3):
            pezzo = "".join(t[i:i + n])
            if len(pezzo) >= 4:
                p = _somiglia(pezzo)
                if p >= 0.72 and (migliore is None or p >= migliore[0]):
                    migliore = (p, " ".join(t[i + n:]))
        if migliore:
            break
    return migliore[1] if migliore else None


class Ascolta(QThread):
    """Ascolta di continuo (parecord + Vosk, offline). Dopo «Hey Jasmine» passa il comando a finito."""
    stato = pyqtSignal(str)
    comando = pyqtSignal(str)
    sveglia = pyqtSignal(bool)  # True: ti sta aspettando (abbassa la radio); False: finito

    def __init__(self):
        super().__init__()
        self._fermo = False
        self._reg = None
        self._muto_fino = 0.0

    def silenzia(self, secondi):
        """Per `secondi` ignora il microfono (Jasmine sta parlando: non deve sentire se stessa)."""
        self._muto_fino = time.monotonic() + secondi

    def ferma(self):
        self._fermo = True
        if self._reg:
            try:
                self._reg.terminate()
            except OSError:
                pass

    def run(self):
        try:
            import vosk
            vosk.SetLogLevel(-1)
            if not os.path.isdir(MODELLO):
                self.stato.emit("Modello vocale non trovato")
                return
            rec = vosk.KaldiRecognizer(vosk.Model(MODELLO), 16000)
            self._reg = subprocess.Popen(
                ["parecord", "--raw", "--format=s16le", "--rate=16000", "--channels=1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except Exception as e:  # noqa: BLE001
            self.stato.emit(f"Microfono non disponibile: {e}")
            return
        self.stato.emit("In ascolto: di' «Hey Jasmine»")
        attesa_comando = 0  # passi (0,1 s) rimasti per ascoltare il comando
        try:
            while not self._fermo:
                dati = self._reg.stdout.read(3200)
                if not dati:
                    break
                if time.monotonic() < self._muto_fino:
                    rec.Reset()
                    continue
                if attesa_comando:
                    attesa_comando -= 1
                    if attesa_comando == 0:
                        self.stato.emit("In ascolto: di' «Hey Jasmine»")
                        self.sveglia.emit(False)
                if not rec.AcceptWaveform(dati):
                    continue
                testo = json.loads(rec.Result()).get("text", "").strip()
                if not testo:
                    continue
                if attesa_comando:
                    attesa_comando = 0
                    self.sveglia.emit(False)
                    self.comando.emit(testo)
                    self.stato.emit("In ascolto: di' «Hey Jasmine»")
                    continue
                resto = cerca_sveglia(testo)
                if resto is None:
                    continue  # parlavi d'altro: ignoro e non mostro nulla
                if resto.strip():
                    self.comando.emit(resto)
                else:
                    self.stato.emit("Sì? Dimmi…")
                    self.sveglia.emit(True)
                    attesa_comando = 80  # 8 secondi
        finally:
            self.sveglia.emit(False)
            if self._reg:
                self._reg.terminate()
                self._reg.wait()


class SceltaApp(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scegli un'app")
        self.resize(420, 520)
        self.scelta = None
        lay = QVBoxLayout(self)
        self.cerca = QLineEdit()
        self.cerca.setPlaceholderText("Cerca tra le app installate…")
        self.cerca.textChanged.connect(self.filtra)
        lay.addWidget(self.cerca)
        self.lista = QListWidget()
        self.lista.setIconSize(QSize(32, 32))
        self.lista.itemActivated.connect(self.ok)
        lay.addWidget(self.lista)
        riga = QHBoxLayout()
        altro = QPushButton("Scegli un file…")
        altro.clicked.connect(self.da_file)
        annulla = QPushButton("Annulla")
        annulla.clicked.connect(self.reject)
        riga.addWidget(altro)
        riga.addStretch()
        riga.addWidget(annulla)
        lay.addLayout(riga)
        for v in app_installate():
            it = QListWidgetItem(icona_da(v["icon"]), v["name"])
            it.setData(Qt.ItemDataRole.UserRole, v)
            self.lista.addItem(it)
        self.cerca.setFocus()

    def filtra(self, testo):
        t = testo.lower()
        for i in range(self.lista.count()):
            self.lista.item(i).setHidden(t not in self.lista.item(i).text().lower())

    def ok(self, item):
        self.scelta = item.data(Qt.ItemDataRole.UserRole)
        self.accept()

    def da_file(self):
        percorso, _ = QFileDialog.getOpenFileName(self, "Scegli un programma o uno script")
        if percorso:
            self.scelta = {"name": os.path.basename(percorso),
                           "exec": shlex.quote(percorso), "icon": ""}
            self.accept()


class Riquadro(QToolButton):
    """Un riquadro del cruscotto: si trascina tenendo premuto il mouse e si lascia su un altro."""
    scambia = pyqtSignal(int, int, int, int)  # da (r, c) a (r, c)

    def __init__(self, r, c, pieno):
        super().__init__()
        self.r, self.c, self.pieno = r, c, pieno
        self._inizio = None
        self.setAcceptDrops(True)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._inizio = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (self.pieno and self._inizio is not None and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position().toPoint() - self._inizio).manhattanLength() > 8):
            self._inizio = None
            dati = QMimeData()
            dati.setData("application/x-jasmine-riquadro", f"{self.r},{self.c}".encode())
            drag = QDrag(self)
            drag.setMimeData(dati)
            drag.setPixmap(self.grab().scaled(60, 60, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
            drag.setHotSpot(QPoint(30, 30))
            self.setDown(False)
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat("application/x-jasmine-riquadro"):
            e.acceptProposedAction()

    def dropEvent(self, e):
        try:
            r, c = (int(x) for x in bytes(e.mimeData().data("application/x-jasmine-riquadro")).decode().split(","))
        except ValueError:
            return
        e.acceptProposedAction()
        if (r, c) != (self.r, self.c):
            self.scambia.emit(r, c, self.r, self.c)


class Cruscotto(QWidget):
    parlando = pyqtSignal(bool)  # emesso dal thread della voce: gli occhi cambiano colore

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Jasmine")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setWindowFlag(Qt.WindowType.Tool)  # non compare nell'elenco delle finestre in basso: c'è l'icona nella barra
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(STILE)
        self.slot, pos, self.ascolto_attivo, self.parla_attiva = carica_config()
        self.trascina = None
        self.timer_occhi = QTimer(self)
        self.timer_occhi.setInterval(150)
        self.timer_occhi.timeout.connect(self.controlla_voce)
        self.parlando.connect(self.occhi)

        fuori = QVBoxLayout(self)
        fuori.setContentsMargins(S(14), S(10), S(14), S(18))  # spazio per l'ombra
        self.pannello = QWidget()
        self.pannello.setObjectName("pannello")
        fuori.addWidget(self.pannello)
        ombra = QGraphicsDropShadowEffect(self)
        ombra.setBlurRadius(S(28))
        ombra.setOffset(0, S(5))
        ombra.setColor(QColor(0, 0, 0, 150))
        self.pannello.setGraphicsEffect(ombra)
        corpo = QHBoxLayout(self.pannello)
        corpo.setContentsMargins(S(20), S(14), S(20), S(20))
        corpo.setSpacing(S(20))

        def carica(file):
            q = QPixmap(file)
            return q if q.isNull() else q.scaledToHeight(ALTEZZA_ROBOT, Qt.TransformationMode.SmoothTransformation)
        pm = carica(IMMAGINE)
        self.pm_normale, self.pm_parla = pm, carica(IMMAGINE_PARLA)
        self.robot = QLabel()
        self.robot.setPixmap(pm)
        self.robot.setFixedSize(max(pm.width(), S(200)), ALTEZZA_ROBOT)
        self.robot.setCursor(Qt.CursorShape.SizeAllCursor)
        self.robot.setToolTip("Trascina per spostare Jasmine")
        corpo.addWidget(self.robot)

        destra = QVBoxLayout()
        testa = QHBoxLayout()
        titolo = QLabel("JASMINE")
        titolo.setObjectName("titolo")
        chiudi = QToolButton()
        chiudi.setObjectName("chiudi")
        chiudi.setText("✕")
        chiudi.setToolTip("Chiudi")
        chiudi.setCursor(Qt.CursorShape.PointingHandCursor)
        chiudi.setToolTip("Nascondi (Jasmine resta nella barra e continua ad ascoltare)")
        chiudi.clicked.connect(self.nascondi)
        self.voce = QToolButton()
        self.voce.setObjectName("voce")
        ic = QIcon.fromTheme("audio-input-microphone")
        if ic.isNull():
            self.voce.setText("Parla")
        else:
            self.voce.setIcon(icona_chiara(ic, S(22)))
            self.voce.setIconSize(QSize(S(22), S(22)))
        self.voce.setCheckable(True)
        self.voce.setToolTip("Attiva/disattiva l'ascolto: di' «Hey Jasmine, apri …»")
        self.voce.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voce.toggled.connect(self.imposta_ascolto)
        self.voce.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.voce.customContextMenuRequested.connect(self.menu_voce)
        self.stato = QLabel("")
        self.stato.setObjectName("stato")
        self.ascoltatore = None
        self._gen = 0
        self.player = None
        self.radio_proc = None
        self.radio_url = None
        testa.addWidget(titolo)
        testa.addSpacing(S(14))
        testa.addWidget(self.voce)
        testa.addWidget(self.stato)
        testa.addStretch()
        testa.addWidget(chiudi)
        destra.addLayout(testa)
        destra.addSpacing(S(6))
        self.griglia = QGridLayout()
        self.griglia.setSpacing(S(9))
        destra.addLayout(self.griglia, 1)
        corpo.addLayout(destra, 1)

        self.bottoni = {}
        self.ridisegna()
        self.crea_icona_barra()
        self.prepara_voce()
        if self.ascolto_attivo:
            QTimer.singleShot(600, lambda: self.voce.setChecked(True))
        if pos and isinstance(pos, list) and len(pos) == 2:
            self.move(int(pos[0]), int(pos[1]))

    def ridisegna(self):
        for b in self.bottoni.values():
            self.griglia.removeWidget(b)
            b.deleteLater()
        self.bottoni = {}
        for r in range(RIGHE):
            for c in range(COLONNE):
                voce = self.slot[r][c]
                b = Riquadro(r, c, bool(voce))
                b.scambia.connect(self.sposta)
                b.setFixedSize(LATO_RIQUADRO, LATO_RIQUADRO)
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(
                    lambda p, r=r, c=c, b=b: self.menu(r, c, b.mapToGlobal(p)))
                if voce:
                    b.setObjectName("slot")
                    if voce.get("exec") == "radio":
                        st = stazione(voce.get("stazione"))
                        b.setIcon(icona_da(st["icon"]))
                        b.setToolTip(f"Radio — {st['name']} (tasto destro per cambiare)")
                    else:
                        b.setIcon(icona_da(voce.get("icon", "")))
                    b.setIconSize(QSize(LATO_ICONA, LATO_ICONA))
                    if voce.get("exec") != "radio":
                        b.setToolTip(voce["name"])
                    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                    b.setCursor(Qt.CursorShape.PointingHandCursor)
                    b.clicked.connect(lambda _, r=r, c=c: self.lancia(r, c))
                else:
                    b.setObjectName("vuoto")
                    b.setText("+")
                    b.setToolTip("Aggiungi un'app")
                    b.setCursor(Qt.CursorShape.PointingHandCursor)
                    b.clicked.connect(lambda _, r=r, c=c: self.scegli(r, c))
                b.setStyleSheet("")  # forza il ricalcolo dello stile dopo setObjectName
                self.griglia.addWidget(b, r, c)
                self.bottoni[(r, c)] = b

    @staticmethod
    def accorcia(nome, massimo=13):
        return nome if len(nome) <= massimo else nome[:massimo - 1] + "…"

    def radio_accesa(self):
        return self.radio_proc is not None and self.radio_proc.poll() is None

    def parla(self, testo):
        """Jasmine dice `testo` ad alta voce: voce neurale Piper (offline), o espeak se Piper manca."""
        if not self.parla_attiva:
            return
        self._gen += 1
        threading.Thread(target=self._parla, args=(testo, self._gen), daemon=True).start()

    def _parla(self, testo, gen):
        wav = wav_di(testo) if piper_pronto() else None
        if gen != self._gen:  # nel frattempo è partita una frase più recente
            return
        try:
            if self.player and self.player.poll() is None:
                self.player.terminate()
            if wav:
                with wave.open(wav) as w:
                    durata = w.getnframes() / w.getframerate()
                cmd = ["paplay", wav]
            else:
                durata = 0.8 + 0.075 * len(testo)
                cmd = ["spd-say", "-l", "it", "-o", "espeak-ng", "-t", "female1", "-r", "-5", testo]
            if self.ascoltatore and self.ascoltatore.isRunning():
                self.ascoltatore.silenzia(durata + 0.6)  # il microfono non deve sentire Jasmine
            self.player = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
            self.parlando.emit(True)
        except (OSError, subprocess.SubprocessError, wave.Error):
            pass

    def occhi(self, parla):
        """Occhi verdi mentre Jasmine parla, blu il resto del tempo."""
        if parla and not self.pm_parla.isNull():
            self.robot.setPixmap(self.pm_parla)
            self.timer_occhi.start()

    def controlla_voce(self):
        if self.player is None or self.player.poll() is not None:
            self.timer_occhi.stop()
            self.robot.setPixmap(self.pm_normale)

    def prepara_voce(self):
        """In sottofondo: prepara le frasi più usate, così Jasmine risponde subito."""
        if not (self.parla_attiva and piper_pronto()):
            return
        frasi = ["Sì?", "Non ho capito.", "Radio spenta.", "Ciao, sono Jasmine."]
        frasi += [f"Accendo {x['name']}." for x in RADIO]
        frasi += [f"Apro {v['name']}." for riga in self.slot for v in riga if v and v.get("exec") != "radio"]
        threading.Thread(target=lambda: [wav_di(f) for f in frasi], daemon=True).start()

    def risveglio(self, acceso):
        if acceso:
            self.parla("Sì?")

    def imposta_parla(self, acceso):
        self.parla_attiva = acceso
        self.salva()
        if acceso:
            self.parla("Ciao, sono Jasmine.")

    def menu_voce(self, punto):
        m = QMenu(self)
        a = m.addAction("Jasmine parla")
        a.setCheckable(True)
        a.setChecked(self.parla_attiva)
        if m.exec(self.voce.mapToGlobal(punto)) == a:
            self.imposta_parla(not self.parla_attiva)

    def abbassa_radio(self, abbassa):
        """Mentre Jasmine ti ascolta la radio scende al 15%, poi torna al volume di prima."""
        if self.radio_accesa():
            volume_radio(self.radio_proc.pid, 15 if abbassa else 100)

    def ferma_radio(self):
        if self.radio_accesa():
            self.radio_proc.terminate()
            try:
                self.radio_proc.wait(2)
            except subprocess.TimeoutExpired:
                self.radio_proc.kill()
        self.radio_proc = None

    def suona(self, nome, spegni_se_uguale=False):
        """Accende la stazione `nome` (una radio alla volta). Se è già in onda e spegni_se_uguale, la spegne."""
        st = stazione(nome)
        era_questa = self.radio_accesa() and self.radio_url == st["url"]
        self.ferma_radio()
        if era_questa and spegni_se_uguale:
            self.stato.setText("Radio spenta")
            return
        try:
            self.radio_proc = subprocess.Popen(
                ["cvlc", "--intf", "dummy", "--no-video", st["url"]],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.radio_url = st["url"]
            self.stato.setText(f"In onda: {st['name']}")
        except OSError as e:
            self.stato.setText(f"Radio non partita: {e}")

    def riquadro_radio(self):
        for r in range(RIGHE):
            for c in range(COLONNE):
                v = self.slot[r][c]
                if v and v.get("exec") == "radio":
                    return r, c
        return None

    def lancia(self, r, c):
        voce = self.slot[r][c]
        if voce.get("exec") == "radio":
            self.suona(voce.get("stazione"), spegni_se_uguale=True)
            return
        errore = avvia(voce["exec"])
        if errore:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Jasmine", f"Non riesco ad avviare «{voce['name']}».\n\n{errore}")

    def sposta(self, r1, c1, r2, c2):
        """Scambia due riquadri (se la destinazione è vuota, sposta soltanto)."""
        self.slot[r1][c1], self.slot[r2][c2] = self.slot[r2][c2], self.slot[r1][c1]
        self.salva()
        QTimer.singleShot(0, self.ridisegna)  # fuori dal drop: i bottoni vengono ricreati

    def scegli(self, r, c):
        dlg = SceltaApp(self)
        if dlg.exec() and dlg.scelta:
            self.slot[r][c] = dlg.scelta
            self.salva()
            self.ridisegna()

    def menu(self, r, c, punto):
        m = QMenu(self)
        voce = self.slot[r][c]
        if voce and voce.get("exec") == "radio":
            scelte = {}
            for x in RADIO:
                az = m.addAction(x["name"])
                az.setCheckable(True)
                az.setChecked(x["name"] == voce.get("stazione"))
                scelte[az] = x["name"]
            m.addSeparator()
            togli = m.addAction("Togli dal cruscotto")
            az = m.exec(punto)
            if az in scelte:
                voce["stazione"] = scelte[az]
                self.salva()
                self.ridisegna()
                if self.radio_accesa():  # sta suonando: passa subito alla nuova stazione
                    self.suona(scelte[az])
            elif az == togli:
                self.ferma_radio()
                self.slot[r][c] = None
                self.salva()
                self.ridisegna()
        elif voce:
            a1 = m.addAction("Cambia app…")
            a2 = m.addAction("Togli dal cruscotto")
            az = m.exec(punto)
            if az == a1:
                self.scegli(r, c)
            elif az == a2:
                self.slot[r][c] = None
                self.salva()
                self.ridisegna()
        else:
            a1 = m.addAction("Aggiungi app…")
            a2 = m.addAction("Aggiungi Radio") if not self.riquadro_radio() else None
            az = m.exec(punto)
            if az is None:
                return
            if az == a1:
                self.scegli(r, c)
            elif az == a2:
                self.slot[r][c] = nuovo_riquadro_radio()
                self.salva()
                self.ridisegna()

    def imposta_ascolto(self, acceso):
        self.ascolto_attivo = acceso
        if acceso:
            if not (self.ascoltatore and self.ascoltatore.isRunning()):
                self.ascoltatore = Ascolta()
                self.ascoltatore.stato.connect(self.stato.setText)
                self.ascoltatore.comando.connect(self.capito)
                self.ascoltatore.sveglia.connect(self.abbassa_radio)
                self.ascoltatore.sveglia.connect(self.risveglio)
                self.ascoltatore.start()
        else:
            self.ferma_ascolto()
            self.stato.setText("")
        self.salva()

    def ferma_ascolto(self):
        if self.ascoltatore and self.ascoltatore.isRunning():
            self.ascoltatore.ferma()
            self.ascoltatore.wait(2000)

    def capito(self, testo):
        if PAROLE_STOP & set(re.findall(r"[a-zàèéìòù]+", testo.lower())) and self.radio_accesa():
            self.ferma_radio()
            self.stato.setText("Radio spenta")
            self.parla("Radio spenta.")
            return
        rr = self.riquadro_radio()
        if rr:
            parole = [p for p in re.findall(r"[a-zàèéìòù0-9]+", testo.lower()) if p not in PAROLE_COMANDO]
            nome = None if parole == ["radio"] else trova_stazione(testo)  # «metti la radio»: l'ultima usata
            if nome or parole == ["radio"]:
                if nome:  # la stazione scelta a voce diventa quella del riquadro
                    self.slot[rr[0]][rr[1]]["stazione"] = nome
                    self.salva()
                    self.ridisegna()
                nome = nome or self.slot[rr[0]][rr[1]]["stazione"]
                self.suona(nome)
                self.parla(f"Accendo {nome}.")
                return
        pos = trova_slot(testo, self.slot)
        if pos:
            nome = self.slot[pos[0]][pos[1]]["name"]
            self.stato.setText(f"«{testo}» → {nome}")
            self.lancia(*pos)
            self.parla(f"Apro {nome}.")
        else:
            self.stato.setText(f"Ho sentito «{testo}»: nessuna app corrisponde")
            self.parla("Non ho capito.")

    def crea_icona_barra(self):
        """Icona nella barra di sistema: clic = mostra/nascondi; il menu ha ascolto ed Esci."""
        self.esco = False
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(QIcon(os.path.join(QUI, "icona.png")), self)
        self.tray.setToolTip("Jasmine")
        menu = QMenu()
        self.az_mostra = menu.addAction("Mostra Jasmine")
        self.az_mostra.triggered.connect(self.mostra_nascondi)
        self.az_ascolto = menu.addAction("Ascolto con la voce")
        self.az_ascolto.setCheckable(True)
        self.az_ascolto.setChecked(self.ascolto_attivo)
        self.az_ascolto.triggered.connect(self.voce.setChecked)
        self.voce.toggled.connect(self.az_ascolto.setChecked)
        menu.addSeparator()
        menu.addAction("Esci").triggered.connect(self.esci)
        menu.aboutToShow.connect(lambda: self.az_mostra.setText(
            "Nascondi Jasmine" if self.isVisible() else "Mostra Jasmine"))
        self.tray.setContextMenu(menu)
        self.menu_barra = menu  # lo tengo vivo
        self.tray.activated.connect(
            lambda motivo: self.mostra_nascondi()
            if motivo == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def mostra_nascondi(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()

    def nascondi(self):
        if self.tray:
            self.hide()
        else:  # niente barra di sistema: la ✕ chiude davvero
            self.esci()

    def esci(self):
        self.esco = True
        self.close()
        QApplication.quit()

    def closeEvent(self, e):
        if self.tray and not self.esco:  # chiusura dal gestore finestre: resto nella barra
            e.ignore()
            self.hide()
            return
        if self.player and self.player.poll() is None:
            self.player.terminate()
        self.ferma_radio()
        self.ferma_ascolto()
        self.salva()
        super().closeEvent(e)

    def salva(self):
        try:
            salva_config(self.slot, [self.x(), self.y(), ][:2], self.ascolto_attivo, self.parla_attiva)
        except OSError:
            pass

    # spostamento finestra trascinando il robot
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.robot.geometry().translated(
                self.pannello.pos()).contains(e.position().toPoint()):
            self.trascina = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self.trascina is not None:
            self.move(e.globalPosition().toPoint() - self.trascina)

    def mouseReleaseEvent(self, e):
        if self.trascina is not None:
            self.trascina = None
            self.salva()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.nascondi()



def main():
    app = QApplication(sys.argv)
    app.setApplicationName("jasmine")
    app.setDesktopFileName("cruscotto")
    app.setQuitOnLastWindowClosed(False)  # nascosta nella barra, Jasmine continua a girare
    w = Cruscotto()
    app.commitDataRequest.connect(lambda _mgr: setattr(w, "esco", True))  # spegnimento del PC: non restare nella barra
    w.show()
    if not os.path.exists(CONFIG):
        geo = app.primaryScreen().availableGeometry()
        w.move(geo.center() - QPoint(w.width() // 2, w.height() // 2))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
