# ZenCool

Control de ventiladores minimalista y moderno en la bandeja del sistema de Windows, diseñado **exclusivamente para notebooks ASUS**.

Permite regular manualmente la velocidad del ventilador (incluyendo **0%**), volver al modo automático de Windows/BIOS o usar **curvas de temperatura personalizadas** con múltiples perfiles, todo sin que Windows pida permisos de administrador (UAC) cada vez que iniciás sesión.

---

## Descarga e instalación (1 clic)

1. Descargá el instalador único: **[`ZenCool-Setup.exe`](dist/ZenCool-Setup.exe)**
2. Hacé doble clic en `ZenCool-Setup.exe` y aceptá el permiso de administrador **por única vez**.
3. ¡Listo! ZenCool se instala en `C:\Program Files\ZenCool`, configura el inicio automático con Windows y abre el ícono en tu bandeja del sistema.

> **Compatibilidad:** Solo funciona en **notebooks ASUS** con Windows 64 bits (Windows 8.1, 10 u 11) donde funcione el **Diagnóstico de ventilador** en la app oficial **MyASUS**.

---

## Dispositivos compatibles y requisitos

Según la documentación del proyecto original (`Karmel0x/AsusFanControl`), es compatible con prácticamente cualquier **notebook ASUS moderna** que cuente con soporte en MyASUS, incluyendo las familias:

- **ASUS VivoBook**
- **ASUS ZenBook**
- **ASUS TUF Gaming**
- **ROG Strix / ROG Zephyrus / ROG Flow**

### Requisitos del sistema
- **Sistema operativo:** Windows 10 / 11 (64 bits) (también compatible con Windows 8.1 64 bits).
- **Drivers de ASUS:** tener instalado el driver **ASUS System Control Interface** (se instala junto con **MyASUS**).
- **Sin `PsExec` ni bloqueos de driver:** las versiones recientes del driver de ASUS (como `3.1.41.0` o superiores) bloquean el acceso si el proceso no corre como `SYSTEM`. ZenCool resuelve esto automáticamente ejecutando su servicio interno (`ZenCoolService`) como `NT AUTHORITY\SYSTEM`, sin pedir UAC ni requerir scripts externos.

---

## Características principales

- **Inicio automático sin UAC:** utiliza un servicio de Windows en segundo plano (`ZenCoolService`) que se comunica con la interfaz en la bandeja del sistema mediante Named Pipes.
- **3 modos de funcionamiento:**
  - **Auto:** devuelve el control 100% a Windows / ASUS / BIOS.
  - **Manual (0% a 100%):** control fijo directo, incluyendo **0%** para detener el ventilador por completo.
  - **Curva:** ajusta la velocidad automáticamente cada **500 ms** según la temperatura de la CPU, con histéresis suave para evitar aceleraciones molestas.
- **Múltiples perfiles de curva:**
  - Incluye por defecto **`Mi Curva`** y **`Máx. 75 °C`** (pensada para mantener la notebook por debajo de 75 °C siendo lo más silenciosa posible en uso liviano).
  - Editor gráfico interactivo: arrastrá puntos, doble clic para agregar, clic derecho para borrar, y botones para crear nuevos perfiles o eliminarlos.
- **Interfaz limpia y adaptada a DPI:** popup oscuro matte ubicado por encima de la barra de tareas sin superponerse con los íconos.
- **Persistencia:** tu último modo y tus perfiles de curva se guardan en `config.txt` y se restauran automáticamente al reiniciar la PC.

---

## Cómo compilar desde el código fuente

No necesitás instalar Visual Studio ni SDKs externos: alcanza con el compilador `.NET Framework 4.x` (`csc.exe`) que ya viene incluido en Windows.

```bat
build.bat
```

Esto genera:
- `dist\ZenCool.exe` — la aplicación principal (tray + servicio).
- `dist\ZenCool-Setup.exe` — el instalador único con todo embebido.

---

## Estructura del proyecto

```text
ZenCool/
├── src/
│   ├── ZenCool.cs         # App de bandeja, popup, editor de curvas y servicio Windows
│   └── ZenCoolSetup.cs    # Instalador y desinstalador en un solo archivo
├── lib/
│   ├── AsusFanControl.exe # Bindings .NET para AsusWinIO64
│   └── AsusWinIO64.dll    # Librería nativa de control térmico ASUS
├── dist/
│   ├── ZenCool.exe        # Binario compilado
│   └── ZenCool-Setup.exe  # Instalador listo para compartir
├── build.bat              # Script de compilación
├── LICENSE
└── README.md
```

---

## Desinstalación

Podés desinstalar ZenCool por completo ejecutando desde consola (como administrador) o creando un acceso directo con el parámetro:

```bat
ZenCool-Setup.exe --uninstall
```

---

## Créditos

Basado en la librería nativa `AsusWinIO64.dll` (ASUSTek Computer Inc.) y en el proyecto original [Karmel0x/AsusFanControl](https://github.com/Karmel0x/AsusFanControl) para el acceso al controlador térmico de ASUS.
