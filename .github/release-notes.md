# UE4 Mod Launcher V1.7

## English

### Bug fixes
- **Your own mods in `~mods` were taken or overwritten:** when the game closed, the launcher moved every `.pak` in the folder into the profile, including the ones you had put there yourself, and overwrote files with the same name. Now it only touches the mods it deployed, and a file with the same name is set aside and put back.
- **UUU did nothing:** the option saved the path but UUU was never opened. Now its program opens together with the game; you inject from its own window.
- **The launcher never came back after playing:** if the game's `.exe` was in its top folder, the launcher waited for every program in the Steam folder, Steam included.
- **Mods left behind if they were locked when the game closed:** the launcher forgot about them. Now it remembers and tries again.
- **Resetting app data could lose mods:** `.PAK` files in capitals were deleted, and so was everything if an error happened halfway. Mods are no longer moved at all.
- **Opening the launcher twice** pulled the mods out of a running game. Now the open window is brought to the front.
- **Games that need administrator rights** can now be launched.
- **Confirmations hidden behind another notice** (for example when deleting a profile) are now shown right away.
- The window fits small or scaled screens and can be resized.

### New
- **`.zip` files:** add mods straight from a `.zip`.
- **`.utoc`, `.ucas` and `.sig` files** travel with their `.pak`.
- **Paks folder detected automatically** when you pick the game's `.exe`.
- **Mod list:** filter, switch all on or off, delete mods, and see their size.
- **Rename profiles.**
- **Log file** in Settings, to help track down errors.

### Improvements
- The launcher is minimised while you play instead of disappearing, and you can return the mods by hand if it does not notice that the game has closed.

---

## Español

### Correcciones
- **Se llevaba o sobrescribía tus propios mods de `~mods`:** al cerrar el juego, el launcher movía al perfil todos los `.pak` de la carpeta, también los que habías puesto tú, y sobrescribía los que se llamaran igual. Ahora solo toca los mods que ha puesto él, y un archivo con el mismo nombre se aparta y se devuelve a su sitio.
- **El UUU no hacía nada:** la opción guardaba la ruta, pero el UUU nunca se abría. Ahora su programa se abre junto con el juego; la inyección la haces desde su ventana.
- **El launcher no volvía después de jugar:** si el `.exe` del juego estaba en su carpeta principal, el launcher esperaba a que se cerraran todos los programas de la carpeta de Steam, incluido Steam.
- **Mods olvidados si estaban bloqueados al cerrar el juego:** el launcher perdía la cuenta de ellos. Ahora los recuerda y vuelve a intentarlo.
- **Restaurar los datos de la app podía perder mods:** los `.PAK` en mayúsculas se borraban, y también todo lo demás si había un error a mitad. Ahora los mods ni se mueven.
- **Abrir el launcher dos veces** sacaba los mods de un juego en marcha. Ahora se muestra la ventana que ya estaba abierta.
- **Los juegos que piden permisos de administrador** ya se pueden iniciar.
- **Las confirmaciones tapadas por otro aviso** (por ejemplo, al eliminar un perfil) ahora se muestran al momento.
- La ventana se adapta a pantallas pequeñas o con escala y se puede redimensionar.

### Nuevo
- **Archivos `.zip`:** añade mods directamente desde un `.zip`.
- **Los archivos `.utoc`, `.ucas` y `.sig`** van siempre con su `.pak`.
- **La carpeta Paks se detecta sola** al elegir el `.exe` del juego.
- **Lista de mods:** filtra, activa o desactiva todos, elimina mods y mira cuánto ocupan.
- **Renombrar perfiles.**
- **Archivo de registro** en Ajustes, para ayudar a localizar errores.

### Mejoras
- El launcher se minimiza mientras juegas en vez de desaparecer, y puedes devolver los mods a mano si no detecta que el juego se ha cerrado.
