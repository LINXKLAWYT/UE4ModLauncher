# ENGLISH VERSION:

# UE4 Mod Launcher

A desktop launcher for games built with Unreal Engine 4 that manage
their mods using `.pak` files. Instead of manually copying and pasting mods
into the game's `~mods` folder every time you want to play (and removing
them afterward), the app handles this automatically, using a separate
profile for each game.

## What does it do?

- **Per-game profiles**: Each profile stores the path to the game's `.exe`,
the path to its `Paks` folder, and its own collection of mods.
- **Automatic deployment**: When you click "Play," the launcher moves the
profile's `.pak` files to the game's `~mods` folder, launches the executable,
waits for the game to close, and moves the mods back to the profile folder—
all without manual intervention.
- **Your own files are safe**: Only the mods the launcher deployed are taken
out of `~mods`. If the game already had a file with the same name, it is set
aside and put back afterwards.
- **Crash recovery**: If the launcher closes unexpectedly (crash, power
outage, forced close) while mods were deployed, it automatically recovers
them the next time it opens, rather than leaving them stranded in the
game folder.
- **In-app mod management**: Add `.pak` files or `.zip` archives containing them
(the originals are not altered), switch mods on or off, filter and delete them,
or open the profile's mod folder. `.utoc`, `.ucas` and `.sig` files travel with
their `.pak`.
- **Paks detection**: Pick the game's `.exe` and its `Paks` folder is filled in.
- **Multilingual support**: Interface available in Spanish and English,
switchable via Settings.
- **AppData storage**: Profiles and settings are saved in
`%LOCALAPPDATA%\UE4ModLauncher`; it does not depend on the `.exe`
location or require administrator privileges.

## Optional Universal UE4 Unlocker (UUU)

The launcher allows for the optional use of **Universal UE4 Unlocker (UUU)**
via the settings for each profile. You can enable or disable the use of UUU
via the corresponding checkbox, so it is not necessary to use UUU
for every game.

The setting is saved with the game profile, meaning each profile
can have its own configuration.

### Where to install / download UUU

The launcher does **not** include the Universal UE4 Unlocker binaries. Download
the UUU directly from the official FRAMED guide:

**Official Universal UE4 Unlocker page:**  
https://framedsc.com/GeneralGuides/universal_ue4_consoleunlocker.htm

The FRAMED page currently lists **Universal UE4 Unlocker v3.0.21** and states
that the UUU v3 binaries are distributed only from that site. After downloading
the UUU ZIP from there, extract it to a folder and select `UuuClient.exe` in
this launcher with **Browse** (if you select the `.dll`, the launcher looks for
the program next to it).

When you launch a game with UUU enabled, the launcher opens UUU as well. You
then pick the game's process and inject from UUU's own window: the launcher
does not inject anything itself.

Do not download or redistribute the UUU binaries from unofficial mirrors.

## Data location (migrate profiles)

By default profiles, mods and the crash-recovery state live in
`%LOCALAPPDATA%\UE4ModLauncher`. In **Settings → Data location** you can move
them to another folder or drive:

1. Click **Browse** (or type a path) and pick the folder where you want them.
2. The launcher always creates a folder named `UE4ModLauncher` inside it, with
   `Profiles` below that. For example, picking `D:\Games` stores everything in
   `D:\Games\UE4ModLauncher\Profiles`.
3. Click **Migrate profiles** and confirm. Profiles and their mods are copied,
   the copy is verified, the new location is saved and only then is the old
   folder removed. If anything fails, nothing is changed.

**Back to AppData** returns them to the default folder. The launcher's settings
file and the pointer to the chosen folder always stay in AppData, so if the
custom folder is unavailable (for example an unplugged drive) the app starts
with AppData and warns you. The migration is blocked while mods from an
unfinished session are still in a game folder: restart the launcher so it
recovers them first.

## Update check

Every time the app starts it checks the latest release on GitHub in the
background. If a newer version exists, it offers to open the
[releases page](https://github.com/LINXKLAWYT/UE4ModLauncher/releases). If
you are offline or there is nothing new, nothing is shown. When you publish a
release, set `APP_VERSION` in `config.py` to the same number as the release tag.

## Requirements

- Python 3.10+ (only if running or compiling from source code)
- See `requirements.txt`:
- `customtkinter` — graphical interface
- `Pillow` — for displaying the logo within the application
- `psutil` *(optional, recommended)* — allows for more reliable detection
of when the game has actually closed, even for titles that use a
"launcher" executable that starts the actual game and then closes itself

## Usage

1. Open the application and click **➕ New** to create a profile.
2. Select it from the dropdown menu; its settings will appear on the right.
3. Enter the path to the game's `.exe` and its `Paks` folder, then press
**Save** (or simply switch profiles / close the application — it saves
automatically).
4. Use **➕ Add mods** to include your `.pak` files in the profile.
5. Click **▶ Start game**.

## Compiling the .exe

```
pyinstaller --noconfirm --clean --onefile --windowed --icon=icon.ico --add-data "logo.png;." --add-data "icon.ico;." --name "UE4ModLauncher" main.py
```

The resulting executable is located at `dist\UE4ModLauncher.exe`.

GitHub Actions does the same on its own (`.github/workflows/build.yml`): it runs
the tests on every push, and pushing a tag such as `V1.7` creates a **draft**
release with the `.exe` attached, ready to review and publish. The release text
comes from `.github/release-notes.md`.

Tests: `python -m unittest discover -s tests`

## Project Structure

- `main.py` — entry point
- `ui/` — graphical interface (CustomTkinter), all inside a single window:
  - `app.py` — main window, screen switching, update check
  - `home_view.py` — profiles, mod list, play button, profile fields
  - `settings_view.py` — settings screen (language, version)
  - `banner.py` — in-window notification bar (replaces pop-up dialogs)
- `core.py` — profile logic, mod management, and game launching
- `updater.py` — GitHub update check
- `config.py` — data paths, bundled resources (logo/icon), and interface text (ES/EN)

The app opens no extra windows: settings is a screen, creating a profile is an
inline form, and messages and confirmations (e.g. deleting a profile) appear in
a bar inside the window. The only system dialogs left are the file/folder pickers.

## License

This project is distributed under the MIT License. See the
[`LICENSE`](LICENSE) file for details.

## Disclaimer

This launcher is an unofficial third-party tool. It is not affiliated with
Epic Games or the developers of the games it supports. Using
mods may violate the terms of service of certain games —
please check the rules before use, especially for titles featuring anti-cheat
systems or competitive multiplayer.

# SPANISH VERSION:

# UE4 Mod Launcher

Un lanzador de escritorio para juegos hechos con Unreal Engine 4 que gestionan
sus mods mediante archivos `.pak`. En lugar de copiar y pegar mods a mano
dentro de la carpeta `~mods` del juego cada vez que quieres jugar (y volver a
sacarlos después), la app lo hace automáticamente, con un perfil independiente
por cada juego.

## ¿Qué hace?

- **Perfiles por juego**: cada perfil guarda la ruta al `.exe` del juego, la
  ruta a su carpeta `Paks`, y su propia colección de mods.
- **Despliegue automático**: al pulsar "Jugar", el launcher mueve los `.pak`
  del perfil a la carpeta `~mods` del juego, lanza el ejecutable, espera a que
  el juego se cierre y devuelve los mods a la carpeta del perfil — todo sin
  intervención manual.
- **Tus archivos están a salvo**: de `~mods` solo se retiran los mods que puso el
  launcher. Si el juego ya tenía un archivo con el mismo nombre, se aparta y se
  devuelve a su sitio después.
- **Recuperación ante cierres inesperados**: si el launcher se cierra de
  golpe (crash, corte de luz, cierre forzado) mientras un juego tenía mods
  desplegados, la próxima vez que se abra los recupera automáticamente en
  vez de dejarlos perdidos dentro de la carpeta del juego.
- **Gestión de mods sin salir de la app**: añade archivos `.pak` o `.zip` que los
  contengan (sin tocar los originales), actívalos o desactívalos, fíltralos,
  elimínalos o abre la carpeta del perfil. Los `.utoc`, `.ucas` y `.sig` van
  siempre con su `.pak`.
- **Detección de Paks**: eliges el `.exe` del juego y su carpeta `Paks` se rellena sola.
- **Multilenguaje**: interfaz en español e inglés, cambiable desde Ajustes.
- **Datos en AppData**: los perfiles y ajustes se guardan en
  `%LOCALAPPDATA%\UE4ModLauncher`, no dependen de dónde se ejecute el `.exe`
  ni de permisos de administrador.
  
## Universal UE4 Unlocker (UUU) opcional

El launcher permite usar **Universal UE4 Unlocker (UUU)** de forma opcional
desde los ajustes de cada perfil. Puedes activar o desactivar el uso de UUU
mediante la casilla correspondiente, por lo que no es necesario utilizar UUU
en todos los juegos.

La opción se guarda junto con el perfil del juego, de modo que cada perfil
puede tener su propia configuración.

Descárgalo de la [página oficial](https://framedsc.com/GeneralGuides/universal_ue4_consoleunlocker.htm),
extráelo y selecciona `UuuClient.exe` con **Buscar** (si eliges el `.dll`, el
launcher busca el programa que está a su lado). Al iniciar el juego se abre
también el UUU; desde su ventana eliges el proceso del juego e inyectas. El
launcher no inyecta nada por su cuenta.

## Ubicación de los datos (migrar perfiles)

Por defecto los perfiles, los mods y el estado de recuperación están en
`%LOCALAPPDATA%\UE4ModLauncher`. En **Ajustes → Ubicación de los datos** puedes
llevarlos a otra carpeta o disco:

1. Pulsa **Buscar** (o escribe una ruta) y elige la carpeta donde los quieres.
2. El launcher crea siempre dentro una carpeta llamada `UE4ModLauncher`, y
   debajo `Profiles`. Por ejemplo, si eliges `D:\Juegos`, todo queda en
   `D:\Juegos\UE4ModLauncher\Profiles`.
3. Pulsa **Migrar perfiles** y confirma. Se copian los perfiles y sus mods, se
   verifica la copia, se guarda la nueva ubicación y solo entonces se borra la
   carpeta anterior. Si algo falla, no se cambia nada.

**Volver a AppData** los devuelve a la carpeta por defecto. El archivo de
ajustes del launcher y el puntero a la carpeta elegida se quedan siempre en
AppData, así que si la carpeta personalizada no está disponible (por ejemplo,
un disco desconectado) la app arranca con AppData y te avisa. La migración se
bloquea mientras queden mods de una sesión sin cerrar en la carpeta de un juego:
reinicia el launcher para que los recupere antes.

## Buscar actualizaciones

Cada vez que abres la aplicación se comprueba en segundo plano la última
release de GitHub. Si hay una versión más nueva, te ofrece abrir la
[página de releases](https://github.com/LINXKLAWYT/UE4ModLauncher/releases).
Sin conexión o sin novedades no se muestra nada. Al publicar una release,
pon en `APP_VERSION` (`config.py`) el mismo número que el tag de la release.

## Requisitos

- Python 3.10+ (solo si se ejecuta o se compila desde el código fuente)
- Ver `requirements.txt`:
  - `customtkinter` — interfaz gráfica
  - `Pillow` — para mostrar el logo dentro de la app
  - `psutil` *(opcional, recomendado)* — permite detectar con más fiabilidad
    cuándo se ha cerrado realmente el juego, incluso en títulos que usan un
    ejecutable "lanzador" que arranca el juego real y se cierra solo

## Uso

1. Abre la app y pulsa **➕ Nuevo** para crear un perfil.
2. Selecciónalo en el desplegable: a la derecha aparecen sus ajustes.
3. Rellena la ruta del `.exe` del juego y la de su carpeta `Paks`, y pulsa
   **Guardar** (o simplemente cambia de perfil / cierra la app — se guarda
   solo).
4. Usa **➕ Añadir mods** para meter tus archivos `.pak` en el perfil.
5. Pulsa **▶ Iniciar juego**.

## Compilar el .exe

```
pyinstaller --noconfirm --clean --onefile --windowed --icon=icon.ico --add-data "logo.png;." --add-data "icon.ico;." --name "UE4ModLauncher" main.py
```

El ejecutable resultante queda en `dist\UE4ModLauncher.exe`.

GitHub Actions hace lo mismo por su cuenta (`.github/workflows/build.yml`): pasa
los tests en cada push y, al subir un tag como `V1.7`, crea una release en
**borrador** con el `.exe` adjunto, lista para revisar y publicar. El texto de
la release sale de `.github/release-notes.md`.

Tests: `python -m unittest discover -s tests`

## Estructura del proyecto

- `main.py` — punto de entrada
- `ui/` — interfaz gráfica (CustomTkinter), todo dentro de una sola ventana:
  - `app.py` — ventana principal, cambio de pantallas, búsqueda de actualizaciones
  - `home_view.py` — perfiles, lista de mods, botón de jugar y campos del perfil
  - `settings_view.py` — pantalla de ajustes (idioma, versión)
  - `banner.py` — barra de avisos dentro de la ventana (sustituye a los cuadros emergentes)
- `core.py` — lógica de perfiles, movimiento de mods y lanzamiento del juego
- `updater.py` — comprobación de actualizaciones en GitHub
- `config.py` — rutas de datos, recursos empaquetados (logo/icono) y textos de la interfaz (ES/EN)

La aplicación no abre ventanas aparte: los ajustes son una pantalla, crear un
perfil es un formulario en línea, y los mensajes y confirmaciones (por ejemplo,
eliminar un perfil) aparecen en una barra dentro de la ventana. Lo único que
queda son los selectores de archivos y carpetas del sistema.

## Licencia

Este proyecto se distribuye bajo la licencia MIT. Consulta el archivo
[`LICENSE`](LICENSE) para más detalles.

## Aviso

Este launcher es una herramienta de terceros no oficial. No está afiliado a
Epic Games ni a los desarrolladores de los juegos con los que se use. El uso
de mods puede infringir los términos de servicio de algunos juegos —
infórmate antes de usarlo, especialmente en títulos con anti-cheat o
multijugador competitivo.
