"""
Ventana principal. Una sola ventana con dos pantallas (Inicio y Ajustes) y
una barra de avisos; no se abre ninguna ventana aparte.
"""
import gc
import os
import queue
import threading
import webbrowser

import customtkinter as ctk
from PIL import Image

import updater
import config
import game_console
from config import ConfigManager, LOGO_PNG, ICON_ICO, APP_VERSION, HELP_URL, log
from core import ModLogic
from ui import theme
from ui.banner import NotificationBar
from ui.console_view import ConsoleView
from ui.home_view import HomeView
from ui.settings_view import SettingsView

theme.apply()


class ModLauncher(ctk.CTk):
    def __init__(self):
        super().__init__()

        ModLogic.ensure_directories()
        self.cfg = ConfigManager()

        self._update_queue = queue.Queue()  # hilo de actualizaciones -> hilo principal
        self._task_queue = queue.Queue()    # hilo de migración/reinicio -> hilo principal
        self.busy = False                   # True mientras se juega, migra o restaura
        self.playing = False                # True mientras el juego está abierto
        self._current_view = "home"

        self.title(self.cfg.get_text("title"))
        self._set_initial_size()
        self._set_window_icon(self)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_top_bar()

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=20, pady=(0, 20))

        # La barra de avisos aparece justo encima del contenido.
        self.banner = NotificationBar(self, before=self.body)

        self.home = HomeView(self.body, self)
        self.settings_view = SettingsView(self.body, self)
        self.console_view = ConsoleView(self.body, self)
        self.show_view("home")

        # Si el launcher se cerró a la fuerza con mods desplegados en la
        # carpeta del juego, recuperarlos ahora.
        self.after(300, self._check_recovery)
        # Avisar si la carpeta de datos personalizada no está disponible.
        self.after(600, self._check_location)
        # Buscar versión nueva en GitHub (hilo aparte, nunca bloquea la UI).
        self.after(1200, self._start_update_check)

    # ==================================================================
    # Estructura
    # ==================================================================

    @staticmethod
    def _set_window_icon(window):
        if os.path.exists(ICON_ICO):
            try:
                window.iconbitmap(ICON_ICO)
            except Exception:
                pass

    def _set_initial_size(self):
        """920x800, o lo que quepa: en portátiles o con la pantalla al 150%
        el botón de jugar quedaba fuera de la pantalla."""
        scale = ctk.ScalingTracker.get_window_scaling(self)
        max_w = int(self.winfo_screenwidth() / scale) - 20
        max_h = int(self.winfo_screenheight() / scale) - 90
        w, h = min(920, max_w), min(800, max_h)
        self.geometry(f"{w}x{h}")
        self.minsize(min(900, w), min(600, h))

    def report_callback_exception(self, exc, val, tb):
        """Errores inesperados de la interfaz: al registro y a la vista (el
        .exe no tiene consola, antes se perdían en silencio)."""
        log.error("Unexpected UI error", exc_info=(exc, val, tb))
        try:
            self.notify("error", f"{exc.__name__}: {val}", title=self.cfg.get_text("err_title"))
        except Exception:
            pass

    @staticmethod
    def start_thread(target, *args):
        """Lanza un hilo. Antes se limpian aquí los widgets ya destruidos: si
        los recoge Python desde otro hilo, tkinter se queda esperando."""
        gc.collect()
        threading.Thread(target=target, args=args, daemon=True).start()

    def set_busy(self, busy):
        """Bloquea todo lo que no debe tocarse mientras se juega, migra o
        restaura (los mods pueden estar a medio mover)."""
        self.busy = busy
        self.nav["settings"].configure(state="disabled" if self.playing else "normal")
        self.home.refresh_busy()
        self.settings_view.refresh_busy()

    def _build_top_bar(self):
        self.top_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.top_frame.pack(fill="x", padx=20, pady=15)

        self.logo_image = None
        if os.path.exists(LOGO_PNG):
            try:
                pil_logo = Image.open(LOGO_PNG)
                self.logo_image = ctk.CTkImage(light_image=pil_logo, dark_image=pil_logo, size=(46, 46))
                self.lbl_logo = ctk.CTkLabel(self.top_frame, image=self.logo_image, text="")
                self.lbl_logo.pack(side="left", padx=(0, 12))
            except Exception:
                self.logo_image = None

        titles = ctk.CTkFrame(self.top_frame, fg_color="transparent")
        titles.pack(side="left")
        self.lbl_title = ctk.CTkLabel(titles, text="UE4 Mod Launcher", font=theme.font(20, bold=True), height=24)
        self.lbl_title.pack(anchor="w")
        ctk.CTkLabel(titles, text=f"v{APP_VERSION}", font=theme.font(12, mono=True), height=16,
                     text_color=theme.ACCENT).pack(anchor="w")

        # Navegación. "Ayuda" abre la web; las demás son pantallas de la app.
        self.btn_help = ctk.CTkButton(self.top_frame, text="", width=80, height=34,
                                      command=lambda: webbrowser.open(HELP_URL), **theme.QUIET)
        self.btn_help.pack(side="right", padx=(6, 0))
        self.nav = {}
        for name in ("settings", "console", "home"):
            self.nav[name] = ctk.CTkButton(self.top_frame, text="", width=90, height=34,
                                           command=lambda n=name: self.show_view(n), **theme.QUIET)
            self.nav[name].pack(side="right", padx=(6, 0))
        self._refresh_nav()

    def show_view(self, name):
        views = {"home": self.home, "console": self.console_view, "settings": self.settings_view}
        for view in views.values():
            view.pack_forget()
        if name != "home":
            self.home.persist()  # guardar lo escrito antes de salir de Inicio
        if name == "settings":
            self.settings_view.refresh_location()
        views[name].pack(fill="both", expand=True)
        self._current_view = name
        self._refresh_nav()

    def _refresh_nav(self):
        t = self.cfg.get_text
        for name, key in (("home", "nav_home"), ("console", "nav_console"), ("settings", "settings")):
            active = name == self._current_view
            self.nav[name].configure(
                text=t(key), text_color=theme.ACCENT if active else theme.MUTED,
                fg_color=theme.SURFACE_2 if active else "transparent")
        self.btn_help.configure(text=t("btn_help") + " ↗")

    # ==================================================================
    # Avisos y confirmaciones (en lugar de cuadros emergentes)
    # ==================================================================

    def notify(self, kind, text, title="", actions=None, sticky=False, key=None):
        self.banner.push(kind, text, title=title, actions=actions, sticky=sticky, key=key)

    def confirm(self, text, on_yes, title="", yes_label=None, no_label=None, key=None, while_busy=False):
        t = self.cfg.get_text

        def accepted():
            # La pregunta pudo quedarse abierta y empezar otra cosa entretanto.
            if self.busy and not while_busy:
                self.notify("info", t("busy"))
            else:
                on_yes()

        self.banner.push(
            "question", text, title=title,
            actions=[(yes_label or t("btn_yes"), accepted), (no_label or t("btn_cancel"), None)],
            key=key,
        )

    # ==================================================================
    # Recuperación tras un cierre inesperado
    # ==================================================================

    def _check_recovery(self):
        game_console.cleanup()   # nuestro mod, si se quedó dentro de un UE4SS del juego
        recovery = ModLogic.recover_pending_state()
        if recovery is None:
            return
        t = self.cfg.get_text
        if recovery["recovered"]:
            self.notify("info", t("recovered_msg", count=len(recovery["recovered"])),
                        title=t("recovered_title"), sticky=True)
            self.home.load_mods_list()
        if recovery["failed"]:
            names = "\n".join(f"- {name}" for name, _ in recovery["failed"][:8])
            self.notify("warning", t("recovery_failed_msg", profile=recovery["profile"], files=names),
                        title=t("recovered_title"))

    def _check_location(self):
        if config.LOCATION_PROBLEM:
            self.notify("warning", self.cfg.get_text("loc_missing", path=config.LOCATION_PROBLEM),
                        title=self.cfg.get_text("loc_title"), sticky=True, key="location")

    # ==================================================================
    # Migrar los perfiles a otra ubicación
    # ==================================================================

    def _run_task(self, work, on_done):
        """Ejecuta work() en otro hilo y on_done(resultado) en el principal."""
        def worker():
            try:
                result = work()
            except Exception as e:  # nunca dejar la app esperando para siempre
                log.exception("Background task failed")
                result = {"success": False, "error": "unexpected", "detail": str(e), "profiles": []}
            self._task_queue.put(result)

        def poll():
            try:
                result = self._task_queue.get_nowait()
            except queue.Empty:
                self.after(200, poll)
                return
            self.set_busy(False)
            on_done(result)

        self.set_busy(True)
        self.start_thread(worker)
        self.after(200, poll)

    def migrate_profiles(self, new_root):
        if self.busy:
            return
        self.home.persist()  # no perder lo escrito en los campos del perfil
        self.notify("info", self.cfg.get_text("loc_busy"), sticky=True, key="migration")
        self._run_task(lambda: ModLogic.migrate_profiles(new_root), self._on_migration_done)

    def _on_migration_done(self, result):
        t = self.cfg.get_text
        self.banner.resolve("migration")  # quitar el "migrando…"
        err = result.get("error")
        if err:
            msgs = {
                "unexpected": t("loc_err_unexpected", detail=result.get("detail", "")),
                "same_location": t("loc_err_same"),
                "nested": t("loc_err_nested"),
                "pending_state": t("loc_err_pending"),
                "not_writable": t("loc_err_writable", detail=result.get("detail", "")),
                "target_not_empty": t("loc_err_notempty", path=os.path.join(result.get("root", ""), "Profiles")),
                "copy_failed": t("loc_err_copy", detail=result.get("detail", "")),
                "verify_failed": t("loc_err_verify"),
                "pointer_failed": t("loc_err_pointer"),
            }
            self.notify("error", msgs.get(err, err), title=t("err_title"), sticky=True)
            return

        # Las rutas ya apuntan a la nueva carpeta: volver a leer perfiles y mods.
        self.home.update_profile_dropdown()
        self.home.load_mods_list()
        self.settings_view.ent_loc.delete(0, "end")
        self.settings_view.refresh_location()
        path = os.path.join(result["root"], "Profiles")
        if result.get("leftover"):
            self.notify("warning", t("loc_done_leftover", path=path), sticky=True)
        else:
            self.notify("success", t("loc_done", path=path, count=result["profiles"]),
                        title=t("loc_done_title"), sticky=True)

    # ==================================================================
    # Buscar actualizaciones
    # ==================================================================

    def _start_update_check(self):
        threading.Thread(
            target=lambda: self._update_queue.put(updater.check_for_update()),
            daemon=True,
        ).start()
        self.after(500, self._poll_update_result)

    def _poll_update_result(self):
        try:
            info = self._update_queue.get_nowait()
        except queue.Empty:
            self.after(500, self._poll_update_result)
            return
        if not info:
            return
        t = self.cfg.get_text
        self.notify(
            "info",
            t("update_msg_short", latest=info["latest"], current=APP_VERSION),
            title=t("update_title"),
            actions=[
                (t("btn_download"), lambda: webbrowser.open(info["url"])),
                (t("btn_later"), None),
            ],
        )

    # ==================================================================
    # Restaurar datos de la app (conservando los mods)
    # ==================================================================

    def reset_app_data(self):
        if self.busy:
            return
        self.notify("info", self.cfg.get_text("reset_running"), sticky=True, key="reset")
        self._run_task(ModLogic.reset_appdata_keep_mods, self._on_reset_done)

    def _on_reset_done(self, result):
        self.banner.resolve("reset")
        if not result["success"]:
            t = self.cfg.get_text
            error = result.get("detail") or result.get("error") or ""
            if error == "pending_state":
                error = t("err_pending_state")
            self.notify(
                "error",
                t("reset_failed", error=error),
                title=self.cfg.get_text("err_title"),
            )
            return

        # El archivo de ajustes se borró y se volvió a crear con los
        # valores por defecto - recargarlo en memoria también.
        self.cfg = ConfigManager()
        self.home.cfg = self.cfg
        self.settings_view.cfg = self.cfg

        self.title(self.cfg.get_text("title"))
        self._refresh_nav()
        self.home.update_profile_dropdown()
        self.home.load_mods_list()
        self.home.apply_language()
        self.settings_view.apply_language()
        self.console_view.apply_language()

        self.notify("success", self.cfg.get_text("reset_done", count=len(result["profiles"])), sticky=True)

    # ==================================================================
    # Idioma y cierre
    # ==================================================================

    def change_language(self, selected_lang):
        self.cfg.data["language"] = selected_lang
        self.cfg.save()

        self.title(self.cfg.get_text("title"))
        self._refresh_nav()
        self.home.apply_language()
        self.settings_view.apply_language()
        self.console_view.apply_language()

    def _on_close(self):
        t = self.cfg.get_text
        if self.playing:
            self.deiconify()
            self.confirm(t("close_playing_msg"), on_yes=self._close_now,
                         title=t("close_playing_title"), yes_label=t("btn_close_anyway"),
                         key="game", while_busy=True)
            return
        if self.busy:
            self.notify("info", t("busy"))
            return
        self._close_now()

    def _close_now(self):
        # No perder cambios en curso al cerrar la ventana.
        self.home.persist()
        self.destroy()
