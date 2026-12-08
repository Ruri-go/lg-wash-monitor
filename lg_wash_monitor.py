"""Aplicación de bandeja para la lavasecadora LG Wash Monitor."""

import asyncio
import ctypes
import json
import os
import queue
import threading
import tkinter as tk
import uuid
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, messagebox

import pystray
from aiohttp import ClientError, ClientSession, ClientTimeout
from PIL import Image, ImageDraw, ImageTk
from pystray._util.win32 import NIF_INFO, NIM_MODIFY, WM_LBUTTONUP, WM_RBUTTONUP
from thinqconnect.country import Country
from thinqconnect.thinq_api import ThinQAPIException

from diagnostico_thinq import detectar_fin, resumir_estado
from thinq_lectura import ThinQSoloLectura


INTERVALO = 30
VENTANA_RECUPERACION = 5 * 60
SIN_SONIDO = 0x10  # NIIF_NOSOUND
ESTADOS = {
    "POWER_OFF": "Apagada",
    "RUNNING": "Lavando",
    "RINSING": "Enjuagando",
    "SPINNING": "Centrifugando",
    "DRYING": "Secando",
    "PAUSE": "En pausa",
    "PAUSED": "En pausa",
    "END": "Ciclo terminado",
}


def dibujar_icono():
    imagen = Image.new("RGBA", (128, 128))
    dibujo = ImageDraw.Draw(imagen)
    dibujo.rounded_rectangle((4, 4, 124, 124), 26, fill="#123B41")
    dibujo.rounded_rectangle((30, 21, 98, 107), 12, fill="#E6FAF3")
    dibujo.rounded_rectangle((40, 31, 59, 37), 3, fill="#123B41")
    dibujo.ellipse((77, 29, 87, 39), fill="#008974")
    dibujo.ellipse((40, 46, 88, 94), fill="#123B41")
    dibujo.ellipse((47, 53, 81, 87), fill="#52E2BE")
    dibujo.arc((50, 58, 79, 80), 25, 155, fill="#123B41", width=4)
    return imagen


def elegir_lavadora(dispositivos, nombre=""):
    tipos = {"DEVICE_WASHER", "DEVICE_WASHCOMBO_MAIN", "DEVICE_WASHTOWER_WASHER"}
    lavadoras = [
        equipo for equipo in dispositivos or []
        if (equipo.get("deviceInfo") or equipo).get("deviceType") in tipos
        and equipo.get("deviceId")
    ]
    if nombre:
        lavadoras = [
            equipo for equipo in lavadoras
            if ((equipo.get("deviceInfo") or equipo).get("alias") or "").strip().casefold()
            == nombre.casefold()
        ]
    if len(lavadoras) == 1:
        return lavadoras[0]["deviceId"]
    return None


async def monitorear(token, publicar, pais="MX", nombre=""):
    anterior = (None, None)
    reloj = asyncio.get_running_loop().time
    ultima_lectura = None
    interrumpida = False
    identificador = None
    async with ClientSession(timeout=ClientTimeout(total=15)) as sesion:
        api = ThinQSoloLectura(
            session=sesion, access_token=token, country_code=pais,
            client_id=str(uuid.uuid4()),
        )
        while True:
            try:
                if identificador is None:
                    identificador = elegir_lavadora(await api.async_get_device_list(), nombre)
                    if identificador is None:
                        publicar("Sin lavadora identificada",
                                 "Revisa el país y el nombre exacto del equipo en ThinQ.", False)
                        return

                actual = resumir_estado(await api.async_get_device_status(identificador))
                estado, minutos = actual
                if estado is None:
                    interrumpida = True
                    publicar("Estado no disponible", "Reintentando en 30 segundos", False)
                else:
                    ahora = reloj()
                    lapso = ahora - ultima_lectura if ultima_lectura is not None else float("inf")
                    # Tras una interrupción solo cuenta una confirmación explícita de LG.
                    lectura_contigua = not interrumpida and lapso <= INTERVALO * 2
                    confirmacion_reciente = estado == "END" and lapso <= VENTANA_RECUPERACION
                    fin = (lectura_contigua or confirmacion_reciente) and detectar_fin(anterior, actual)
                    etiqueta = ESTADOS.get(estado, estado)
                    tiempo = f"{minutos} min restantes" if minutos is not None else "—"
                    publicar(etiqueta, tiempo, fin, minutos)
                    anterior = actual
                    ultima_lectura = ahora
                    interrumpida = False
            except ThinQAPIException as error:
                interrumpida = True
                publicar("Respuesta de LG", f"{error.error_name} ({error.code})", False)
                if error.code in {"1103", "1218", "1302", "1305", "1309"}:
                    return
            except (ClientError, TimeoutError):
                interrumpida = True
                publicar("Conexión no disponible", "Reintentando en 30 segundos", False)
            await asyncio.sleep(INTERVALO)


class IconoWindows(pystray.Icon):
    def __init__(self, imagen, abrir_panel):
        super().__init__("LGWashMonitor", imagen, "LG Wash Monitor · ThinQ")
        self.abrir_panel = abrir_panel

    def _on_notify(self, wparam, lparam):
        if lparam in (WM_LBUTTONUP, WM_RBUTTONUP):
            punto = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(punto))
            self.abrir_panel(punto.x, punto.y)
        else:
            super()._on_notify(wparam, lparam)

    def aviso(self, mensaje, titulo, silencioso=False):
        if silencioso:
            self._message(NIM_MODIFY, NIF_INFO, szInfo=mensaje,
                          szInfoTitle=titulo, dwInfoFlags=SIN_SONIDO)
        else:
            self.notify(mensaje, titulo)


def guardar_preferencia(config, valor):
    config.parent.mkdir(parents=True, exist_ok=True)
    temporal = config.with_suffix(".tmp")
    temporal.write_text(json.dumps(valor), encoding="utf-8")
    temporal.replace(config)


def mp3_local(archivo):
    if not archivo or not archivo.is_absolute() or archivo.suffix.lower() != ".mp3":
        return False
    if len(archivo.drive) != 2 or not archivo.drive[0].isascii() or not archivo.drive[0].isalpha():
        return False
    if any(caracter in str(archivo)[2:] for caracter in ('"', ':', '\x00', '\r', '\n')):
        return False
    tipo_unidad = ctypes.windll.kernel32.GetDriveTypeW
    tipo_unidad.argtypes = (wintypes.LPCWSTR,)
    tipo_unidad.restype = wintypes.UINT
    if tipo_unidad(archivo.anchor) not in (2, 3, 5, 6):
        return False
    return archivo.is_file()


class Sonido:
    def __init__(self):
        self.config = Path(os.environ["LOCALAPPDATA"]) / "LGWashMonitor" / "sonido.json"
        self.archivo = None
        self.abierto = False
        self.mci = ctypes.WinDLL("winmm.dll", winmode=0x00000800).mciSendStringW
        self.mci.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, wintypes.HWND)
        self.mci.restype = wintypes.DWORD
        try:
            ruta = json.loads(self.config.read_text(encoding="utf-8"))
            if isinstance(ruta, str) and ruta:
                self.archivo = Path(ruta)
        except (OSError, ValueError):
            pass

    def guardar(self, archivo):
        guardar_preferencia(self.config, str(archivo) if archivo else None)
        self.archivo = archivo

    def abrir(self, archivo):
        self.detener()
        if not mp3_local(archivo):
            return False
        self.abierto = self.mci(f'open "{archivo}" type MPEGVideo alias lgwashmonitor', None, 0, None) == 0
        return self.abierto

    def reproducir(self):
        if not self.abrir(self.archivo):
            return False
        if self.mci("play lgwashmonitor", None, 0, None) == 0:
            return True
        self.detener()
        return False

    def detener(self):
        if self.abierto:
            self.mci("close lgwashmonitor", None, 0, None)
            self.abierto = False


class AreaMonitor(ctypes.Structure):
    _fields_ = [
        ("tamano", wintypes.DWORD), ("monitor", wintypes.RECT),
        ("trabajo", wintypes.RECT), ("flags", wintypes.DWORD),
    ]


def area_trabajo(x, y):
    user32 = ctypes.windll.user32
    elegir = user32.MonitorFromPoint
    elegir.argtypes = (wintypes.POINT, wintypes.DWORD)
    elegir.restype = wintypes.HANDLE
    info = AreaMonitor(ctypes.sizeof(AreaMonitor))
    monitor = elegir(wintypes.POINT(x, y), 2)
    obtener = user32.GetMonitorInfoW
    obtener.argtypes = (wintypes.HANDLE, ctypes.POINTER(AreaMonitor))
    return info.trabajo if obtener(monitor, ctypes.byref(info)) else None


def mover_ventana(ventana, x, y, ancho, alto):
    mover = ctypes.windll.user32.SetWindowPos
    mover.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                      ctypes.c_int, ctypes.c_int, wintypes.UINT)
    mover(int(ventana.wm_frame(), 0), None, x, y, ancho, alto, 0x0014)


class PanelBandeja:
    FONDO = "#101E2C"
    TARJETA = "#193245"
    BORDE = "#315165"
    TEXTO = "#F1F8FC"
    SUAVE = "#ACC6D4"
    ACENTO = "#68E5BE"
    ANCHO = 288

    def __init__(self, raiz, imagen, ejecutar):
        self.ejecutar = ejecutar
        self.ancla = None
        self.ventana = tk.Toplevel(raiz, bg=self.BORDE)
        self.ventana.withdraw()
        self.ventana.overrideredirect(True)
        self.ventana.attributes("-topmost", True)
        self.ventana.bind("<Escape>", lambda _: self.ocultar())
        self.ventana.bind("<FocusOut>", lambda _: self.ventana.after_idle(self.revisar_foco))
        cuerpo = tk.Frame(self.ventana, bg=self.FONDO, padx=13, pady=10)
        cuerpo.pack(fill="both", expand=True, padx=1, pady=1)

        cabecera = tk.Frame(cuerpo, bg=self.FONDO)
        cabecera.pack(fill="x", pady=(1, 9))
        self.etiqueta(cabecera, "LG Wash Monitor", 12, negrita=True).pack(side="left")
        self.etiqueta(cabecera, "LG ThinQ", 9, color=self.SUAVE).pack(side="right")

        tarjeta = tk.Frame(cuerpo, bg=self.TARJETA, padx=10, pady=10)
        tarjeta.pack(fill="x", pady=(0, 8))
        self.lavadora = ImageTk.PhotoImage(imagen.resize((60, 60), Image.Resampling.LANCZOS))
        tk.Label(tarjeta, image=self.lavadora, bg=self.TARJETA).grid(
            row=0, column=0, rowspan=3, padx=(0, 9))
        self.etiqueta(tarjeta, "Estado del ciclo", 9, fondo=self.TARJETA,
                      color=self.SUAVE).grid(row=0, column=1, sticky="w")
        self.estado = self.etiqueta(tarjeta, "", 13, fondo=self.TARJETA, negrita=True)
        self.estado.grid(row=1, column=1, sticky="w")
        self.detalle = self.etiqueta(tarjeta, "", 10, fondo=self.TARJETA, color=self.ACENTO)
        self.detalle.grid(row=2, column=1, sticky="w")

        self.token = self.boton(cuerpo, "Ingresar token", lambda: self.accion("token"))
        self.overlay = self.boton(cuerpo, "Mostrar overlay", lambda: self.accion("overlay"))
        self.overlay.pack(fill="x")
        self.sonido = self.boton(cuerpo, "Sonido de alerta   ›", self.alternar_sonido)
        self.sonido.pack(fill="x")
        self.opciones = tk.Frame(cuerpo, bg=self.TARJETA, padx=8, pady=5)
        self.archivo = self.etiqueta(self.opciones, "", 9, fondo=self.TARJETA, color=self.SUAVE)
        self.archivo.pack(anchor="w", padx=6)
        self.boton(self.opciones, "Elegir archivo MP3…", lambda: self.accion("elegir_sonido"),
                   fondo=self.TARJETA).pack(fill="x")
        self.restaurar = self.boton(self.opciones, "Usar sonido de Windows",
                                   lambda: self.accion("restaurar_sonido"), fondo=self.TARJETA)
        self.probar = self.boton(self.opciones, "Probar aviso", lambda: self.accion("prueba"),
                                fondo=self.TARJETA)
        self.probar.pack(fill="x")
        linea = tk.Frame(cuerpo, bg=self.BORDE, height=1)
        linea.pack(fill="x", pady=(6, 3))
        self.boton(cuerpo, "Salir de LG Wash Monitor", lambda: self.accion("salir"),
                   color="#FFAEAE").pack(fill="x")

    def etiqueta(self, padre, texto, tamano, *, fondo=None, color=None, negrita=False):
        return tk.Label(
            padre, text=texto, bg=fondo or self.FONDO, fg=color or self.TEXTO,
            font=("Segoe UI", tamano, "bold" if negrita else "normal"),
            anchor="w", justify="left", wraplength=164,
        )

    def boton(self, padre, texto, comando, *, fondo=None, color=None):
        fondo = fondo or self.FONDO
        color = color or self.TEXTO
        boton = tk.Button(
            padre, text=texto, command=comando, anchor="w", relief="flat", bd=0,
            padx=9, pady=5, font=("Segoe UI", 10), bg=fondo, fg=color,
            activebackground=self.BORDE, activeforeground=color,
            highlightthickness=1, highlightbackground=fondo, highlightcolor=self.ACENTO,
        )
        boton.bind("<Enter>", lambda _: boton.configure(bg=self.BORDE))
        boton.bind("<Leave>", lambda _: boton.configure(bg=fondo))
        boton.bind("<Return>", lambda _: boton.invoke())
        return boton

    def actualizar(self, estado, detalle, necesita_token, archivo, overlay_visible):
        self.estado.configure(text=estado)
        self.detalle.configure(text="" if detalle == "—" else detalle)
        self.archivo.configure(text=archivo.name if archivo else "Sonido de Windows")
        self.overlay.configure(text="Ocultar overlay" if overlay_visible else "Mostrar overlay")
        if necesita_token and not self.token.winfo_manager():
            self.token.pack(fill="x", before=self.overlay)
        elif not necesita_token:
            self.token.pack_forget()
        if archivo and not self.restaurar.winfo_manager():
            self.restaurar.pack(fill="x", before=self.probar)
        elif not archivo:
            self.restaurar.pack_forget()
        if self.ventana.state() == "normal":
            self.posicionar()

    def alternar_sonido(self):
        abierto = bool(self.opciones.winfo_manager())
        if abierto:
            self.opciones.pack_forget()
        else:
            self.opciones.pack(fill="x", after=self.sonido)
        self.sonido.configure(text="Sonido de alerta   ›" if abierto else "Sonido de alerta   ⌄")
        self.posicionar()

    def accion(self, accion):
        self.ocultar()
        self.ejecutar(accion)

    def revisar_foco(self):
        foco = self.ventana.focus_displayof()
        if self.ventana.state() == "normal" and (
            foco is None or foco.winfo_toplevel() != self.ventana
        ):
            self.ocultar()

    def ocultar(self):
        self.ventana.withdraw()

    def mostrar(self, x, y):
        self.ancla = x, y
        self.ventana.deiconify()
        self.posicionar()
        self.ventana.lift()
        self.ventana.focus_force()

    def posicionar(self):
        if self.ancla is None:
            return
        self.ventana.update_idletasks()
        alto = self.ventana.winfo_reqheight()
        x, y = self.ancla
        rect = area_trabajo(x, y)
        if rect is None:
            return
        izquierda = max(rect.left, min(x - self.ANCHO + 18, rect.right - self.ANCHO - 8))
        arriba = max(rect.top, min(y - alto - 12, rect.bottom - alto - 8))
        mover_ventana(self.ventana, izquierda, arriba, self.ANCHO, alto)


class OverlayTiempo:
    ANCHO = 78
    ALTO = 85

    def __init__(self, raiz, imagen):
        self.ventana = tk.Toplevel(raiz, bg=PanelBandeja.BORDE, cursor="fleur")
        self.ventana.withdraw()
        self.ventana.overrideredirect(True)
        self.ventana.attributes("-toolwindow", True, "-topmost", True)
        self.ventana.geometry(f"{self.ANCHO}x{self.ALTO}")
        self.config = Path(os.environ["LOCALAPPDATA"]) / "LGWashMonitor" / "overlay.json"
        self.posicion = self.cargar_posicion()
        self.desfase = None
        cuerpo = tk.Frame(self.ventana, bg=PanelBandeja.TARJETA)
        cuerpo.pack(fill="both", expand=True, padx=1, pady=1)
        self.imagen = ImageTk.PhotoImage(imagen.resize((44, 44), Image.Resampling.LANCZOS))
        tk.Label(cuerpo, image=self.imagen, bg=PanelBandeja.TARJETA).pack(pady=(5, 0))
        self.tiempo = tk.Label(cuerpo, text="—", bg=PanelBandeja.TARJETA,
                               fg=PanelBandeja.ACENTO, font=("Segoe UI", 12, "bold"))
        self.tiempo.pack()
        self.ventana.bind("<ButtonPress-1>", self.iniciar_arrastre)
        self.ventana.bind("<B1-Motion>", self.arrastrar)
        self.ventana.bind("<ButtonRelease-1>", self.terminar_arrastre)

    @property
    def visible(self):
        return self.ventana.state() == "normal"

    def cargar_posicion(self):
        try:
            posicion = json.loads(self.config.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(posicion, list) and len(posicion) == 2 and all(
            type(valor) is int and -(2**31) <= valor < 2**31 for valor in posicion
        ):
            return tuple(posicion)
        return None

    def actualizar(self, minutos):
        texto = f"{minutos} min" if minutos is not None else "—"
        if self.tiempo.cget("text") != texto:
            self.tiempo.configure(text=texto)

    def alternar(self, ancla):
        if self.visible:
            self.ventana.withdraw()
            return
        self.ventana.deiconify()
        self.ventana.update_idletasks()
        user32 = ctypes.windll.user32
        marco = int(self.ventana.wm_frame(), 0)
        estilo = user32.GetWindowLongW
        estilo.argtypes = (wintypes.HWND, ctypes.c_int)
        cambiar = user32.SetWindowLongW
        cambiar.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
        # WS_EX_NOACTIVATE permite arrastrar sin quitarle el foco al juego.
        cambiar(marco, -20, estilo(marco, -20) | 0x08000000)
        if self.posicion is None:
            x, y = ancla or (0, 0)
            rect = area_trabajo(x, y)
            self.posicion = (rect.right - self.ANCHO - 16, rect.top + 16) if rect else (16, 16)
        x, y = self.posicion
        self.encajar(area_trabajo(x, y))

    def mover(self, x, y):
        self.posicion = (x, y)
        mover_ventana(self.ventana, x, y, self.ANCHO, self.ALTO)

    def iniciar_arrastre(self, evento):
        self.desfase = (evento.x_root - self.ventana.winfo_rootx(),
                        evento.y_root - self.ventana.winfo_rooty())

    def arrastrar(self, evento):
        if self.desfase is not None:
            dx, dy = self.desfase
            self.mover(evento.x_root - dx, evento.y_root - dy)

    def terminar_arrastre(self, evento):
        if self.desfase is None:
            return
        self.desfase = None
        self.encajar(area_trabajo(evento.x_root, evento.y_root))
        try:
            guardar_preferencia(self.config, self.posicion)
        except OSError:
            pass

    def encajar(self, rect):
        x, y = self.posicion
        if rect is not None:
            x = max(rect.left, min(x, rect.right - self.ANCHO))
            y = max(rect.top, min(y, rect.bottom - self.ALTO))
        self.mover(x, y)


class Bandeja:
    def __init__(self, ventana):
        self.ventana = ventana
        self.mensajes = queue.SimpleQueue()
        self.hilo = None
        self.bucle = asyncio.new_event_loop()
        self.tarea = None
        self.cerrando = False
        self.estado = "Conecta tu cuenta ThinQ"
        self.tiempo = "—"
        self.token = tk.StringVar()
        self.pais = tk.StringVar(value="MX")
        self.nombre_equipo = tk.StringVar()
        self.sonido = Sonido()

        imagen = dibujar_icono()
        self.imagen = ImageTk.PhotoImage(imagen.resize((46, 46)))
        self.preparar_ventana_token()
        self.panel = PanelBandeja(ventana, imagen, self.enviar)
        self.overlay = OverlayTiempo(ventana, imagen)
        self.icono = IconoWindows(imagen, lambda x, y: self.enviar("panel", x, y))
        self.icono.run_detached()
        self.ventana.after(200, self.procesar_mensajes)
        self.entrada.focus_set()

    def preparar_ventana_token(self):
        fondo = "#102E34"
        self.ventana.title("LG Wash Monitor · Token de LG")
        self.ventana.iconphoto(True, self.imagen)
        self.ventana.configure(bg=fondo)
        self.ventana.resizable(False, False)
        self.ventana.protocol("WM_DELETE_WINDOW", self.ventana.withdraw)
        panel = tk.Frame(self.ventana, bg=fondo, padx=22, pady=18)
        panel.pack(fill="both", expand=True)
        tk.Label(panel, image=self.imagen, bg=fondo).grid(row=0, column=0, rowspan=2, sticky="w")
        tk.Label(panel, text="LG Wash Monitor", font=("Segoe UI", 18, "bold"),
                 bg=fondo, fg="#E6FAF3").grid(row=0, column=1, sticky="w", padx=10)
        tk.Label(panel, text="LG ThinQ", font=("Segoe UI", 10),
                 bg=fondo, fg="#85BFB8").grid(row=1, column=1, sticky="w", padx=10)
        tk.Label(panel, text="Token personal de LG", bg=fondo, fg="#E6FAF3").grid(
            row=2, columnspan=2, sticky="w", pady=(14, 2))
        self.entrada = tk.Entry(panel, textvariable=self.token, show="*", width=38)
        self.entrada.grid(row=3, columnspan=2, sticky="ew")
        self.entrada.bind("<Return>", lambda _: self.conectar())
        tk.Label(panel, text="País de la cuenta (código de dos letras)", bg=fondo, fg="#E6FAF3").grid(
            row=4, columnspan=2, sticky="w", pady=(10, 2))
        tk.Entry(panel, textvariable=self.pais, width=6).grid(row=5, columnspan=2, sticky="w")
        tk.Label(panel, text="Nombre en ThinQ (si tienes varias lavadoras)", bg=fondo, fg="#E6FAF3").grid(
            row=6, columnspan=2, sticky="w", pady=(10, 2))
        tk.Entry(panel, textvariable=self.nombre_equipo).grid(row=7, columnspan=2, sticky="ew")
        self.boton = tk.Button(panel, text="Iniciar monitoreo", command=self.conectar,
                               bg="#52E2BE", fg="#102E34", relief="flat", padx=12)
        self.boton.grid(row=8, columnspan=2, sticky="w", pady=(10, 2))

    def enviar(self, accion, *datos):
        self.mensajes.put((accion, datos))

    def conectar(self):
        token = self.token.get().strip()
        if not token or self.hilo is not None:
            return
        pais = self.pais.get().strip().upper()
        try:
            Country(pais)
        except ValueError:
            messagebox.showerror("País de LG ThinQ", "Ingresa un código de país compatible, como MX, US o ES.",
                                 parent=self.ventana)
            return
        nombre = self.nombre_equipo.get().strip()
        self.token.set("")
        self.entrada.configure(state="disabled")
        self.boton.configure(state="disabled")
        self.ventana.withdraw()
        self.actualizar("Conectando con LG", "—")
        def publicar(estado, detalle, fin, minutos=None):
            self.enviar("estado", estado, detalle, fin, minutos)

        self.tarea = self.bucle.create_task(monitorear(token, publicar, pais, nombre))
        self.hilo = threading.Thread(target=self.ejecutar, name="ThinQ")
        self.hilo.start()

    def ejecutar(self):
        try:
            self.bucle.run_until_complete(self.tarea)
        except asyncio.CancelledError:
            pass
        except Exception:
            self.enviar("estado", "No se pudo consultar LG", "Vuelve a conectar.", False, None)
        finally:
            self.enviar("detenido")

    def actualizar(self, estado, tiempo, minutos=None):
        self.estado, self.tiempo = estado, tiempo
        self.overlay.actualizar(minutos)
        titulo = f"LG Wash Monitor · {estado}" + (f" · {tiempo}" if tiempo != "—" else "")
        self.icono.title = titulo[:63]
        self.actualizar_panel()

    def actualizar_panel(self):
        self.panel.actualizar(
            self.estado, self.tiempo, self.hilo is None, self.sonido.archivo, self.overlay.visible
        )

    def elegir_sonido(self):
        ruta = filedialog.askopenfilename(
            parent=self.ventana, title="Selecciona el sonido de fin de ciclo",
            filetypes=[("Audio MP3", "*.mp3")],
        )
        if not ruta or self.cerrando:
            return
        archivo = Path(ruta)
        if not self.sonido.abrir(archivo):
            messagebox.showerror("Sonido de LG Wash Monitor", "Elige un archivo MP3 de una unidad local.",
                                 parent=self.ventana)
            return
        self.sonido.detener()
        self.guardar_sonido(archivo)

    def guardar_sonido(self, archivo):
        try:
            self.sonido.guardar(archivo)
        except OSError:
            messagebox.showerror("Sonido de LG Wash Monitor", "No se pudo guardar el sonido seleccionado.",
                                 parent=self.ventana)
        self.actualizar_panel()

    def avisar(self, mensaje, titulo):
        personalizado = self.sonido.reproducir()
        self.icono.aviso(mensaje, titulo, silencioso=personalizado)

    def procesar_mensajes(self):
        while not self.cerrando:
            try:
                accion, datos = self.mensajes.get_nowait()
            except queue.Empty:
                break
            if accion == "salir":
                self.salir()
                return
            if accion == "panel":
                self.actualizar_panel()
                self.panel.mostrar(*datos)
            if accion == "overlay":
                self.overlay.alternar(self.panel.ancla)
                self.actualizar_panel()
            if accion == "token" and self.hilo is None:
                self.ventana.deiconify()
                self.ventana.lift()
                self.entrada.focus_set()
            if accion == "estado":
                estado, tiempo, fin, minutos = datos
                self.actualizar(estado, tiempo, minutos)
                if fin:
                    self.avisar("El ciclo de lavado terminó.", "LG Wash Monitor")
            if accion == "elegir_sonido":
                self.elegir_sonido()
            if accion == "restaurar_sonido":
                self.sonido.detener()
                self.guardar_sonido(None)
            if accion == "prueba":
                self.avisar("Los avisos de LG Wash Monitor están activos.", "Prueba de aviso")
            if accion == "detenido":
                self.hilo.join()
                self.hilo = None
                self.tarea = None
                self.entrada.configure(state="normal")
                self.boton.configure(state="normal")
                self.actualizar_panel()
        self.ventana.after(200, self.procesar_mensajes)

    def salir(self):
        if self.cerrando:
            return
        self.cerrando = True
        self.panel.ocultar()
        self.overlay.ventana.withdraw()
        self.ventana.withdraw()
        if self.hilo is not None:
            self.bucle.call_soon_threadsafe(self.tarea.cancel)
            self.hilo.join()
        self.bucle.run_until_complete(self.bucle.shutdown_asyncgens())
        self.bucle.close()
        self.sonido.detener()
        self.icono.remove_notification()
        self.icono.stop()
        self.ventana.destroy()


def main():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    mutex = kernel.CreateMutexW(None, False, "Local\\LGWashMonitorThinQ")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    ya_abierta = ctypes.get_last_error() == 183
    try:
        ventana = tk.Tk()
        if ya_abierta:
            ventana.withdraw()
            messagebox.showinfo("LG Wash Monitor", "La aplicación ya está en la bandeja del sistema.")
            ventana.destroy()
            return
        app = Bandeja(ventana)
        try:
            ventana.mainloop()
        finally:
            app.salir()
    finally:
        kernel.CloseHandle(mutex)


if __name__ == "__main__":
    main()
