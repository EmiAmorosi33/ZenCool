# ZenCool

Control de ventiladores minimalista y moderno en la bandeja del sistema para **Windows y Linux**, diseñado **exclusivamente para notebooks ASUS**.

Permite regular manualmente la velocidad del ventilador (incluyendo **0%** real), volver al modo automático de la BIOS o usar **curvas de temperatura personalizadas** con múltiples perfiles, todo sin pedir permisos de administrador cada vez que iniciás sesión.

---

## Descarga rápida

Elegí tu sistema operativo:

| Sistema operativo | Instalador único | Cómo instalar |
| :--- | :--- | :--- |
| **Windows 10 / 11 (64 bits)** | **[`ZenCool-Setup.exe`](dist/ZenCool-Setup.exe)** | Doble clic y aceptar UAC una sola vez |
| **Linux (64 bits)** | **[`ZenCool-Linux-Setup.sh`](dist/ZenCool-Linux-Setup.sh)** | `sudo bash ZenCool-Linux-Setup.sh` |

> **Compatibilidad:** Diseñado para **notebooks ASUS** donde funciona el **Diagnóstico de ventilador** en **MyASUS** (familias **ZenBook**, **VivoBook**, **TUF Gaming**, **ROG Strix / Zephyrus / Flow**).

---

## Instalación en Windows

1. Descargá el instalador único: **[`ZenCool-Setup.exe`](dist/ZenCool-Setup.exe)**
2. Hacé doble clic en `ZenCool-Setup.exe` y aceptá el permiso de administrador **por única vez**.
3. ¡Listo! ZenCool se instala en `C:\Program Files\ZenCool`, configura el inicio automático con Windows y abre el ícono en tu bandeja del sistema.

### Requisitos (Windows)
- **Sistema operativo:** Windows 10 / 11 (64 bits) (también compatible con Windows 8.1 64 bits).
- **Drivers de ASUS:** tener instalado **ASUS System Control Interface** (viene con **MyASUS**).
- **Sin `PsExec` ni bloqueos de driver:** ZenCool corre su servicio interno (`ZenCoolService`) como `NT AUTHORITY\SYSTEM`, evitando bloqueos de versiones recientes del driver (`3.1.41.0+`) y sin pedir UAC al prender la PC.

### Desinstalación (Windows)

Ejecutá desde consola (como administrador) o con un acceso directo:

```bat
ZenCool-Setup.exe --uninstall
```

---

## Instalación en Linux

En Linux, ZenCool funciona de forma **100% nativa** (interfaz **GTK4 puro + Cairo** que adopta tu tema global sin Libadwaita + servicio `systemd`) comunicándose directamente con el Embedded Controller de ASUS (`0x25C`/`0x25D`) sin depender de MyASUS ni de módulos de kernel externos.

### Opción A — Descargando el instalador único (recomendada)

1. Descargá **[`ZenCool-Linux-Setup.sh`](dist/ZenCool-Linux-Setup.sh)**.
2. Abrí una terminal en la carpeta donde se descargó y ejecutá:

```bash
sudo bash ZenCool-Linux-Setup.sh
```

### Opción B — Instalación en 1 comando desde terminal

```bash
curl -fsSL https://raw.githubusercontent.com/EmiAmorosi33/ZenCool/main/dist/ZenCool-Linux-Setup.sh -o ZenCool-Linux-Setup.sh && sudo bash ZenCool-Linux-Setup.sh
```

*(Si primero querés comprobar si tu notebook ASUS es compatible sin instalar nada, corré `sudo bash ZenCool-Linux-Setup.sh --check`.)*

### Requisitos (Linux)
- **Distribución:** funciona en cualquier distro Linux de 64 bits con `systemd` (**Arch / CachyOS / Manjaro**, **Ubuntu / Debian / Linux Mint / Pop!_OS**, **Fedora**, **openSUSE**, etc.), tanto con **CPU Intel como AMD** y en escritorios **GNOME, KDE Plasma, Hyprland, Sway, Cinnamon o XFCE**.
- **Secure Boot desactivado** (el kernel debe estar sin *lockdown* para que el servicio `root` acceda al EC vía `/dev/port`).
- **Python 3 + GTK4 + PyCairo** (sin Libadwaita; adopta automáticamente tu tema GTK claro/oscuro, bordes y tipografía; el instalador verifica si falta algo y te muestra el comando exacto para tu distribución).
- **Inicio automático en bandeja:** se configura tanto por `/etc/xdg/autostart` (GNOME, KDE, XFCE, Cinnamon) como por servicio de usuario `systemd` (`zencool-tray.service` sobre `graphical-session.target` para Hyprland/Sway/Niri modernos). Si usás un gestor *tiling* manual sin `systemd --user`, agregá `exec-once = zencool --background` a tu configuración.
- En **GNOME**, tener activa la extensión *AppIndicator / KStatusNotifierItem* para ver el ícono en la barra superior (sin ella, la app funciona igual como ventana normal).

### Desinstalación (Linux)

```bash
sudo bash ZenCool-Linux-Setup.sh --uninstall
```

Al desinstalar o detener `zencool.service`, los ventiladores vuelven automáticamente al control de la BIOS.

---

## Características principales

- **Inicio automático sin pedir contraseña/UAC:** servicio en segundo plano (`ZenCoolService` en Windows / `zencool.service` en Linux) comunicado con la interfaz en la bandeja del sistema.
- **3 modos de funcionamiento:**
  - **Auto:** devuelve el control 100% a la BIOS / sistema.
  - **Manual (0% a 100%):** control fijo directo, incluyendo **0%** para detener el ventilador por completo.
  - **Curva:** ajusta la velocidad automáticamente cada **500 ms** según la temperatura de la CPU, con histéresis suave para evitar aceleraciones molestas.
- **Múltiples perfiles de curva:**
  - Incluye por defecto **`Mi Curva`** y **`Máx. 75 °C`** (pensada para mantener la notebook por debajo de 75 °C siendo lo más silenciosa posible en uso liviano).
  - Editor gráfico interactivo: arrastrá puntos, doble clic para agregar, clic derecho para borrar, y botones para crear nuevos perfiles o eliminarlos.
- **Interfaz oscura matte con animaciones:** ventilador giratorio con inercia según las RPM reales, selector segmentado animado y mini vista previa de curva en vivo.
- **Persistencia:** tu último modo y tus perfiles de curva se guardan en `config.txt` y se restauran automáticamente al reiniciar (y en Linux también al volver de suspensión).

---

## Créditos

Basado en la librería nativa `AsusWinIO64.dll` (ASUSTek Computer Inc.) y en el proyecto original [Karmel0x/AsusFanControl](https://github.com/Karmel0x/AsusFanControl) para el acceso al controlador térmico de ASUS, junto con la documentación del protocolo EC de `asus-fan-control-ec` para el port nativo de Linux.
