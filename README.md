# LG Wash Monitor

Aplicación de bandeja para consultar una lavasecadora LG mediante ThinQ Connect.
Muestra la etapa y el tiempo restante, puede poner un contador flotante sobre
otras ventanas y avisa al terminar el ciclo.

## Windows

Descarga una opción desde [Releases](https://github.com/Ruri-go/lg-wash-monitor/releases).

- **LGWashMonitor.exe** se puede copiar a otra PC con Windows de 64 bits y abrir directamente.
- **LGWashMonitor-Setup-1.0.1-x64.exe** instala la app para el usuario actual, agrega
  un acceso en Inicio y permite desinstalarla desde Configuración de Windows.

## Obtener tu token de LG ThinQ

1. Vincula tu lavadora a la app LG ThinQ en el teléfono.
2. Abre el [portal oficial de tokens de LG](https://connect-pat.lgthinq.com/login),
   selecciona el país de tu cuenta e inicia sesión con la misma cuenta.
3. Pulsa **Add New Token**, escribe un nombre y activa **Device List Retrieval**
   y **Device Status Inquiry**. Esos dos permisos bastan para consultar.
4. Pulsa **Create Token**. Guarda el token en privado y pégalo solo en el
   campo de token de la app. La aplicación lo mantiene en memoria durante la sesión.

## Usar la app

1. Abre LG Wash Monitor, pega el token y escribe el código de país que corresponde a
   tu cuenta ThinQ, por ejemplo **MX**, **US** o **ES**.
2. Si tienes una sola lavadora compatible, deja el nombre vacío. Si tienes varias,
   escribe el nombre exacto que aparece en ThinQ y pulsa **Iniciar monitoreo**.
3. Haz clic en el icono de LG Wash Monitor en la bandeja para consultar el ciclo.

La compatibilidad depende de los datos que cada equipo exponga mediante
ThinQ Connect. El tiempo restante requiere que el equipo lo reporte. El aviso usa
el estado de fin de ciclo de LG o, en equipos que envían la secuencia esperada,
la transición del último minuto de centrifugado al apagado.

En la bandeja puedes activar el overlay, elegir un MP3 local, probar el aviso
y salir. **Salir de LG Wash Monitor** detiene el monitoreo. La app se inicia manualmente.

## Compilar desde el código

En Windows de 64 bits, desde PowerShell con Python 3.12 instalado:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\compilar.ps1 -Python .\.venv\Scripts\python.exe
```

Para generar también el instalador, agrega `-Iscc` con la ruta de
`ISCC.exe` de [Inno Setup](https://jrsoftware.org/inno-setup/downloads).
Los archivos compilados quedan en `dist`.
