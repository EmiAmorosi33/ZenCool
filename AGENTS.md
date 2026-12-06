# AGENTS.md — Contexto técnico de ZenCool

Este archivo resume la arquitectura, decisiones técnicas y flujo de trabajo de **ZenCool** para que cualquier agente de IA o desarrollador pueda entender el proyecto rápidamente y continuar mejorándolo sin romper nada.

---

## 1. Qué es ZenCool

**ZenCool** es una aplicación de bandeja del sistema (System Tray) para Windows 10/11 (64 bits), diseñada **exclusivamente para notebooks ASUS** compatibles con `AsusWinIO64.dll` (donde funcione el Diagnóstico de ventilador en MyASUS).

Permite:
- **Auto:** devolver el control a Windows / ASUS / BIOS.
- **Manual (0% a 100%):** fijar cualquier porcentaje, incluyendo **0%** real (ventilador detenido).
- **Curva:** ajustar automáticamente la velocidad según la temperatura de la CPU con múltiples perfiles guardados (`Mi Curva`, `Máx. 75 °C`, y perfiles creados por el usuario).

---

## 2. Arquitectura (por qué está diseñado así)

Las versiones recientes del driver **ASUS System Control Interface** (`3.1.41.0+`) bloquean el acceso a `AsusWinIO64.dll` si el proceso no corre como `NT AUTHORITY\SYSTEM` (por eso proyectos anteriores usaban `run.bat` + `PsExec -i -s`).

Para evitar pedir UAC al usuario cada vez que prende Windows y evitar `PsExec`, ZenCool usa una arquitectura **Servicio + UI en bandeja** dentro de un mismo binario (`ZenCool.exe`):

1. **Servicio de Windows (`ZenCoolService`, argumento `--service`):**
   - Corre en segundo plano como `NT AUTHORITY\SYSTEM` desde el arranque.
   - Inicializa `AsusWinIO64` (`InitializeWinIo()`), ejecuta el loop de curvas cada `500 ms` y persiste la configuración en `config.txt` junto al ejecutable (`C:\Program Files\ZenCool\config.txt`).
   - Expone un **Named Pipe** (`ZenCoolTrayPipe`) con permisos `ReadWrite` para `AuthenticatedUsers`.
2. **Interfaz en bandeja (`ZenCool.exe` sin argumentos):**
   - Corre en la sesión normal del usuario (registrada en `HKLM\Software\Microsoft\Windows\CurrentVersion\Run`).
   - Instancia única protegida por `Mutex` (`Global\ZenCoolSingleInstance`) + `EventWaitHandle` (`ZenCoolShowPopupEvent`).
   - Se comunica con el servicio vía `ZenCoolTrayPipe` (`STATUS`, `MODE AUTO`, `MODE MANUAL <0-100>`, `MODE CURVE`, `SET_PROFILE <idx>`, `SAVE_PROFILES <idx>|<profiles>`).

---

## 3. Estructura de archivos

- `src/ZenCool.cs` — Código completo de la app (servicio Windows, pipe server, `TrayAppContext`, `FanPopupForm`, `SegmentedModeBar`, `ModernSlider`, `MiniCurvePreview`, `CurveEditorForm`).
- `src/ZenCoolSetup.cs` — Instalador y desinstalador (`--uninstall`) en un solo archivo. Embebe `ZenCool.exe`, `AsusFanControl.exe` y `AsusWinIO64.dll` como recursos, detiene servicios previos (`ZenCoolService` / `AsusFanControlService`), instala en `C:\Program Files\ZenCool`, registra el servicio y el inicio automático, y lanza `ZenCool.exe`.
- `lib/AsusFanControl.exe` — Wrapper .NET de `Karmel0x/AsusFanControl` (se referencia en compilación para acceder a `AsusSystemAnalysis.AsusWinIO64`).
- `lib/AsusWinIO64.dll` — Librería nativa de ASUSTek Computer Inc.
- `build.bat` — Compila `dist/ZenCool.exe` y `dist/ZenCool-Setup.exe` usando `csc.exe` de .NET Framework 4.x.
- `dist/` — Binarios compilados listos para distribuir.

---

## 4. Decisiones técnicas importantes (no romper)

1. **Compatibilidad C# 5.0:** `build.bat` compila con `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe` (C# 5). **No usar** sintaxis de C# 6+ (`$""`, `?.`, `nameof`, expression-bodied members, etc.).
2. **Llamada directa a `AsusWinIO64` (no a `AsusControl.SetFanSpeeds`):**
   - `AsusControl.SetFanSpeeds(0)` desactiva el modo test (vuelve a Auto/BIOS).
   - Para soportar **Manual 0%** real, `ZenCool` llama directo a `AsusWinIO64.HealthyTable_SetFanTestMode((char)1)` + `HealthyTable_SetFanPwmDuty(0)`. Para **Auto**, llama a `HealthyTable_SetFanTestMode((char)0)`.
3. **Loop de curva a 500 ms con histéresis:**
   - Sube rápido ante picos de temperatura (`>= 2%` o `>= 1.0 s`) y baja suave (`>= 3%` o `>= 2.5 s`) para evitar oscilaciones molestas del ventilador.
4. **Escalado DPI y barra de tareas:**
   - `SetProcessDPIAware()` + factor `_scale = g.DpiX / 96f` aplicado a todas las coordenadas y tamaños de controles custom.
   - `ShowNearTray()` consulta `FindWindow("Shell_TrayWnd", null)` + `GetWindowRect` para posicionar el popup `12 px` por encima de la barra de tareas, evitando que tape los íconos incluso con ocultamiento automático activado.
5. **Persistencia (`config.txt`):**
   - Guarda `mode`, `manual`, `activeProfile` y `profiles` (`nombre=t:p,...;...`). Migra automáticamente configuraciones legacy (`curve=...`) agregando `Mi Curva` y `Máx. 75 °C`.

---

## 5. Cómo compilar y publicar cambios (Windows)

1. Editar `src/ZenCool.cs` (o `src/ZenCoolSetup.cs`).
2. Ejecutar `build.bat` para regenerar `dist/ZenCool.exe` y `dist/ZenCool-Setup.exe`.
3. Hacer commit y push a `origin main` (`https://github.com/EmiAmorosi33/ZenCool`).
4. Si corresponde una nueva versión, crear un release en GitHub adjuntando `dist/ZenCool-Setup.exe`.

---

## 6. Port nativo para Linux (`linux/`)

El directorio `linux/` implementa el mismo control de hardware y diseño visual de ZenCool en Linux sin depender de `AsusWinIO64.dll` ni de `AsusSAIO.sys`:

- **Protocolo de hardware (verificado en vivo en ASUS Zenbook `UX3404VA`, kernel `7.3.6-3-cachyos`):**
  - El driver de Windows (`AsusWinIO64.dll` → `AsusSAIO.sys` IOCTL `0x80102070`) se comunica con el Embedded Controller (EC) mediante los puertos I/O privados **`0x25C` (datos)** y **`0x25D` (comando/estado)** usando preámbulo `0xFF`, comando `0xBB [0x50]` (versión `HealthyTable`) y comando `0xDD` (tabla 2: `0x30` cantidad de fans, `0x31` modo Auto/Manual, `0x32` índice, `0x33`/`0x34` RPM y `0x35` PWM duty `0–255`).
  - En Linux esto se ejecuta directamente vía `/dev/port` desde el daemon `root` (requiere Secure Boot desactivado / `lockdown=none`), leyendo temperatura CPU desde `coretemp` y RPM desde `hwmon` `asus/fan1_input` (con fallback al tacómetro del EC).
- **Arquitectura Linux (`linux/`):**
  - `linux/zencool_common.py` — Modelos, perfiles (`Mi Curva`, `Máx. 75 °C`), serialización compatible con `config.txt` de Windows, interpolación de curvas y cliente IPC Unix socket.
  - `linux/zencool_ec.py` — Driver EC (`0x25C`/`0x25D`) con lock de serialización y sensores `sysfs`.
  - `linux/zencool_daemon.py` — Servicio `systemd` (`zencool.service`, corre como `root`), loop de curva cada `500 ms` con la misma histéresis que Windows, reaplicación automática tras suspensión/despertar, socket IPC `/run/zencool/zencool.sock`, persistencia en `/etc/zencool/config.txt` y restauración obligatoria a Auto (`0x31 = 0`) al detenerse.
  - `linux/zencool_tray.py` — Ícono de bandeja nativo (`org.kde.StatusNotifierItem` + `com.canonical.dbusmenu` vía `Gio.DBus` y Cairo).
  - `linux/zencool_ui.py` — Interfaz nativa GTK4 puro + Cairo (sin Libadwaita, adopta el tema global GTK claro/oscuro, bordes y tipografía; instancia única `ar.emi.ZenCool`, ventilador giratorio con inercia, barra segmentada `Auto | Manual | Curva`, slider `0%–100%`, mini curva en vivo y editor gráfico interactivo de perfiles).
  - `linux/probe_ec.py` — Utilidad de diagnóstico EC (`--test-write` para prueba controlada con restauración garantizada).
  - `linux/install.sh` / `linux/uninstall.sh` — Instalación y desinstalación limpias de `zencool.service`, `zencool-tray.service` (usuario, `graphical-session.target`), `/usr/local/bin/zencool`, `.desktop`, autostart e ícono SVG.
  - `linux/build-linux.sh` — Empaqueta toda la carpeta `linux/` en el instalador único autoextraíble `dist/ZenCool-Linux-Setup.sh` (soporta instalación, `--check` y `--uninstall`).
