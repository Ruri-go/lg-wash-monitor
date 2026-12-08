"""Consulta de solo lectura para validar una lavasecadora en LG ThinQ."""

import argparse
import asyncio
import base64
import ctypes
import getpass
import json
import subprocess
import uuid
import warnings
from pathlib import Path


def resumir_estado(respuesta):
    """Extrae el estado y tiempo restante de la unidad principal."""
    unidades = respuesta if isinstance(respuesta, list) else [respuesta]
    reportes = [unidad for unidad in unidades if isinstance(unidad, dict)]
    unidad = next(
        (reporte for reporte in reportes
         if (reporte.get("location") or {}).get("locationName") == "MAIN"),
        reportes[0] if len(reportes) == 1 else {},
    )
    estado = (unidad.get("runState") or {}).get("currentState")
    if estado in (None, "POWER_OFF", "END", "COMPLETE", "FINISHED"):
        return estado, None

    timer = unidad.get("timer") or {}
    horas = timer.get("remainHour")
    minutos = timer.get("remainMinute")
    if (type(horas) is int and type(minutos) is int and horas >= 0
            and 0 <= minutos < 60 and (horas or minutos)):
        return estado, horas * 60 + minutos
    return estado, None


def detectar_fin(previo, actual):
    if actual[0] == "END":
        return previo[0] in ("RUNNING", "RINSING", "SPINNING", "DRYING")
    return previo == ("SPINNING", 1) and actual[0] == "POWER_OFF"


def mostrar_aviso_windows():
    script = """
    $ErrorActionPreference = 'Stop'
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $aviso = New-Object System.Windows.Forms.NotifyIcon
    try {
        $aviso.Icon = [System.Drawing.SystemIcons]::Information
        $aviso.Visible = $true
        $aviso.ShowBalloonTip(5000, 'Lavasecadora LG', 'El ciclo de lavado terminó.', 'Info')
        Start-Sleep -Seconds 6
    } finally {
        $aviso.Dispose()
    }
    """
    comando = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        sistema = ctypes.create_unicode_buffer(32768)
        longitud = ctypes.windll.kernel32.GetSystemDirectoryW(sistema, len(sistema))
        if not 0 < longitud < len(sistema):
            raise OSError("No se encontró el directorio del sistema.")
        powershell = Path(sistema.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        subprocess.run(
            [str(powershell), "-NoProfile", "-EncodedCommand", comando],
            creationflags=subprocess.CREATE_NO_WINDOW,
            capture_output=True,
            check=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        print("Windows no pudo mostrar el aviso.", flush=True)
        return False
    return True


async def vigilar(api, identificador):
    previo = (None, None)
    print("Consultando cada 30 segundos. Presiona Ctrl+C para detener.")
    while True:
        actual = resumir_estado(await api.async_get_device_status(identificador))
        if actual[0] is not None and actual != previo:
            estado, minutos = actual
            if estado == "POWER_OFF":
                print("Apagada.", flush=True)
            else:
                restante = f" · {minutos} min restantes" if minutos is not None else ""
                print(f"Estado LG: {estado}{restante}", flush=True)
            if detectar_fin(previo, actual):
                print("Fin de ciclo detectado.", flush=True)
                await asyncio.to_thread(mostrar_aviso_windows)
        previo = actual
        await asyncio.sleep(30)


async def consultar(api, solo_lista, monitor=False):
    dispositivos = await api.async_get_device_list()
    if not dispositivos:
        print("LG ThinQ no devolvió dispositivos para esta cuenta y región.")
        return 1

    for numero, dispositivo in enumerate(dispositivos, 1):
        informacion = dispositivo.get("deviceInfo") or dispositivo
        nombre = informacion.get("alias") or "Sin nombre"
        tipo = informacion.get("deviceType") or "Tipo desconocido"
        modelo = informacion.get("modelName") or "Modelo desconocido"
        print(f"{numero}. {nombre} ({tipo}, {modelo})")

    if solo_lista:
        return 0

    opcion = input("Número de la lavasecadora: ").strip()
    seleccion = next(
        (equipo for numero, equipo in enumerate(dispositivos, 1) if str(numero) == opcion),
        None,
    )
    if seleccion is None:
        print("Selecciona un número de la lista.")
        return 1

    identificador = seleccion.get("deviceId")
    if not identificador:
        print("LG no devolvió el identificador necesario para consultar este equipo.")
        return 1

    if monitor:
        await vigilar(api, identificador)
        return 0

    estado = await api.async_get_device_status(identificador)
    if not estado:
        print("LG no devolvió datos de estado. Repite la consulta con el equipo encendido.")
        return 1

    print(json.dumps(estado, ensure_ascii=False, indent=2))
    return 0


async def diagnostico(pais, solo_lista, monitor):
    from aiohttp import ClientError, ClientSession
    from thinqconnect.thinq_api import ThinQAPIException
    from thinq_lectura import ThinQSoloLectura

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Token personal de LG ThinQ (entrada oculta): ").strip()
    except getpass.GetPassWarning:
        print("Abre el diagnóstico en una consola interactiva para ingresar el token de forma oculta.")
        return 1
    if not token:
        print("Introduce un token para consultar LG ThinQ.")
        return 1

    async with ClientSession() as sesion:
        try:
            api = ThinQSoloLectura(
                session=sesion,
                access_token=token,
                country_code=pais,
                client_id=f"lg-wash-monitor-{uuid.uuid4()}",
            )
            return await consultar(api, solo_lista, monitor)
        except ThinQAPIException as error:
            print(f"LG ThinQ respondió con {error.error_name} ({error.code}).")
            if error.code == "2214" and solo_lista:
                print(f"Falló la consulta de dispositivos registrados para el país {pais}.")
            if error.code == "1222":
                print("El dispositivo figura desconectado. Repite la consulta con el equipo encendido.")
            return 1
        except (ClientError, TimeoutError):
            print("No se pudo completar la conexión con LG ThinQ.")
            return 1
        except ValueError:
            print("Comprueba el código de país de tu cuenta ThinQ.")
            return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pais", default="MX", help="País de la cuenta LG ThinQ (predeterminado: MX)")
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--solo-lista", action="store_true", help="Solo listar equipos de la cuenta")
    modo.add_argument("--monitor", action="store_true", help="Mostrar los cambios de estado del equipo")
    modo.add_argument("--probar-aviso", action="store_true", help="Mostrar un aviso de prueba sin consultar LG")
    args = parser.parse_args()
    if args.probar_aviso:
        return 0 if mostrar_aviso_windows() else 1
    try:
        return asyncio.run(diagnostico(args.pais.upper(), args.solo_lista, args.monitor))
    except ModuleNotFoundError:
        parser.exit(1, "Instala las dependencias con python -m pip install -r requirements.txt\n")
    except (EOFError, KeyboardInterrupt):
        parser.exit(1, "\nConsulta cancelada.\n")


if __name__ == "__main__":
    raise SystemExit(main())
