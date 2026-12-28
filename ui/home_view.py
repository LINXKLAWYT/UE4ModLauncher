"""
Pantalla principal: perfiles, lista de mods, botón de jugar y ajustes del
perfil seleccionado. Crear y eliminar perfiles se hace aquí mismo, con un
formulario y una confirmación dentro de la ventana (sin cuadros emergentes).
"""
import os
import queue
import threading

import customtkinter as ctk
from tkinter import filedialog

from config import log
from core import ModLogic


def format_size(size):
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class HomeView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.cfg = app.cfg

        self._result_queue = queue.Queue()  # hilo de juego -> hilo principal
        self._current_profile = None        # perfil cuyos campos se ven a la derecha
        self._mod_vars = {}                 # nombre del mod -> casilla
        self._mod_rows = {}                 # nombre del mod -> fila en la lista
        self._mod_sizes = {}
        self._renaming = None               # perfil que se está renombrando
        self._stop_waiting = None           # Event: "ya he cerrado el juego"

        self.left_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.left_frame.pack(side="left", fill="both", expand=True, padx=(0, 10))

        self.right_frame = ctk.CTkFrame(self, width=300)
        self.right_frame.pack(side="right", fill="y")
        self.right_frame.pack_propagate(False)  # ancho fijo

        self._build_left_panel()
        self._build_right_panel()

        self.update_profile_dropdown()
        self.load_mods_list()

    def t(self, key, **kwargs):
        return self.cfg.get_text(key, **kwargs)

    # ==================================================================
    # Construcción de la interfaz
    # ==================================================================

    def _build_left_panel(self):
        self.prof_frame = ctk.CTkFrame(self.left_frame)
        self.prof_frame.pack(fill="x", pady=(0, 10))

        self.lbl_profile = ctk.CTkLabel(self.prof_frame, text=self.t("profile"), font=ctk.CTkFont(weight="bold"))
        self.lbl_profile.pack(anchor="w", padx=15, pady=(10, 0))

        self.prof_row = ctk.CTkFrame(self.prof_frame, fg_color="transparent")
        self.prof_row.pack(fill="x", padx=15, pady=(5, 10))

        self.combo_profiles = ctk.CTkOptionMenu(self.prof_row, values=["---"], command=self.on_profile_change, width=170)
        self.combo_profiles.pack(side="left")

        self.btn_new_profile = ctk.CTkButton(self.prof_row, text=self.t("btn_new"), width=80, command=self.start_new_profile)
        self.btn_new_profile.pack(side="left", padx=(8, 0))

        self.btn_rename_profile = ctk.CTkButton(self.prof_row, text=self.t("btn_rename"), width=100, fg_color="gray30", hover_color="gray25", command=self.start_rename_profile)
        self.btn_rename_profile.pack(side="left", padx=(8, 0))

        self.btn_delete_profile = ctk.CTkButton(self.prof_row, text=self.t("btn_delete"), width=90, fg_color="#a71d2a", hover_color="#842030", command=self.delete_selected_profile)
        self.btn_delete_profile.pack(side="left", padx=(8, 0))

        # Formulario del nombre: oculto hasta pulsar "Nuevo" o "Renombrar".
        self.new_row = ctk.CTkFrame(self.prof_frame, fg_color="transparent")
        self.ent_new_name = ctk.CTkEntry(self.new_row, placeholder_text=self.t("new_prof_placeholder"), width=170)
        self.ent_new_name.pack(side="left")
        self.ent_new_name.bind("<Return>", lambda e: self.submit_name_form())
        self.ent_new_name.bind("<Escape>", lambda e: self.cancel_name_form())
        self.btn_new_ok = ctk.CTkButton(self.new_row, text=self.t("btn_create"), width=80, command=self.submit_name_form)
        self.btn_new_ok.pack(side="left", padx=(8, 0))
        self.btn_new_cancel = ctk.CTkButton(self.new_row, text=self.t("btn_cancel"), width=90, fg_color="gray30", hover_color="gray25", command=self.cancel_name_form)
        self.btn_new_cancel.pack(side="left", padx=(8, 0))

        self.mods_row = ctk.CTkFrame(self.prof_frame, fg_color="transparent")
        self.mods_row.pack(fill="x", padx=15, pady=(0, 10))

        self.btn_open_folder = ctk.CTkButton(self.mods_row, text=self.t("btn_open_folder"), width=100, command=self.open_profile_folder)
        self.btn_open_folder.pack(side="left")

        self.btn_add_mods = ctk.CTkButton(self.mods_row, text=self.t("btn_add_mods"), width=150, command=self.add_mods_dialog)
        self.btn_add_mods.pack(side="left", padx=(8, 0))

        self.btn_refresh_mods = ctk.CTkButton(
            self.mods_row, text=self.t("btn_refresh_mods"), width=130, command=self.load_mods_list
        )
        self.btn_refresh_mods.pack(side="left", padx=(8, 0))

        self.mods_frame = ctk.CTkFrame(self.left_frame)
        self.mods_frame.pack(fill="both", expand=True, pady=(0, 10))

        head = ctk.CTkFrame(self.mods_frame, fg_color="transparent")
        head.pack(fill="x", padx=15, pady=(10, 5))
        self.lbl_mods = ctk.CTkLabel(head, text=self.t("mods_list"), font=ctk.CTkFont(weight="bold"))
        self.lbl_mods.pack(side="left")
        self.lbl_mods_count = ctk.CTkLabel(head, text="", text_color="gray")
        self.lbl_mods_count.pack(side="right")

        tools = ctk.CTkFrame(self.mods_frame, fg_color="transparent")
        tools.pack(fill="x", padx=15, pady=(0, 8))
        self.ent_filter = ctk.CTkEntry(tools, placeholder_text=self.t("filter_placeholder"))
        self.ent_filter.pack(side="left", fill="x", expand=True)
        self.ent_filter.bind("<KeyRelease>", lambda e: self._apply_filter())
        self.btn_all = ctk.CTkButton(tools, text=self.t("btn_all"), width=110, fg_color="gray30", hover_color="gray25", command=lambda: self.set_all_mods(True))
        self.btn_all.pack(side="left", padx=(8, 0))
        self.btn_none = ctk.CTkButton(tools, text=self.t("btn_none"), width=110, fg_color="gray30", hover_color="gray25", command=lambda: self.set_all_mods(False))
        self.btn_none.pack(side="left", padx=(8, 0))

        self.mods_checklist = ctk.CTkScrollableFrame(self.mods_frame, fg_color="#1e1e1e")
        self.mods_checklist.pack(fill="both", expand=True, padx=15, pady=(0, 5))
        self.lbl_empty = ctk.CTkLabel(self.mods_checklist, text="", text_color="gray", justify="left", wraplength=420)
        self.lbl_mod_hint = ctk.CTkLabel(self.mods_frame, text=self.t("mods_selection_hint"), text_color="gray")
        self.lbl_mod_hint.pack(anchor="w", padx=15, pady=(0, 8))

        self.btn_play = ctk.CTkButton(self.left_frame, text=self.t("play"), height=50, font=ctk.CTkFont(size=16, weight="bold"), fg_color="#28a745", hover_color="#218838", command=self.play_game)
        self.btn_play.pack(fill="x")

    def _build_right_panel(self):
        self.lbl_profile_settings = ctk.CTkLabel(self.right_frame, text=self.t("cfg_title"), font=ctk.CTkFont(size=15, weight="bold"))
        self.lbl_profile_settings.pack(anchor="w", padx=15, pady=(15, 0))

        self.lbl_profile_settings_sub = ctk.CTkLabel(self.right_frame, text="", text_color="gray")
        self.lbl_profile_settings_sub.pack(anchor="w", padx=15, pady=(0, 10))

        self.lbl_cfg_exe = ctk.CTkLabel(self.right_frame, text=self.t("cfg_exe"))
        self.lbl_cfg_exe.pack(anchor="w", padx=15, pady=(5, 0))
        self.ent_exe = ctk.CTkEntry(self.right_frame)
        self.ent_exe.pack(fill="x", padx=15, pady=5)
        self.btn_browse_exe = ctk.CTkButton(self.right_frame, text=self.t("btn_browse"), command=self.browse_exe)
        self.btn_browse_exe.pack(anchor="e", padx=15)

        self.lbl_cfg_paks = ctk.CTkLabel(self.right_frame, text=self.t("cfg_paks"))
        self.lbl_cfg_paks.pack(anchor="w", padx=15, pady=(15, 0))
        self.ent_paks = ctk.CTkEntry(self.right_frame)
        self.ent_paks.pack(fill="x", padx=15, pady=5)
        self.btn_browse_paks = ctk.CTkButton(self.right_frame, text=self.t("btn_browse"), command=self.browse_paks)
        self.btn_browse_paks.pack(anchor="e", padx=15)

        self.chk_uuu_var = ctk.BooleanVar(value=False)
        self.chk_uuu = ctk.CTkCheckBox(self.right_frame, text=self.t("cfg_uuu"), variable=self.chk_uuu_var,
                                       command=self._update_uuu_visibility)
        self.chk_uuu.pack(anchor="w", padx=15, pady=(20, 0))

        # Ajustes del UUU: solo se muestran con el UUU activado. Los widgets
        # existen siempre, así la ruta guardada se conserva aunque esté oculto.
        self.uuu_frame = ctk.CTkFrame(self.right_frame, fg_color="transparent")
        self.lbl_cfg_uuu_dll = ctk.CTkLabel(self.uuu_frame, text=self.t("cfg_uuu_dll"), wraplength=265, justify="left")
        self.lbl_cfg_uuu_dll.pack(anchor="w", padx=15, pady=(10, 0))
        self.ent_uuu_dll = ctk.CTkEntry(self.uuu_frame)
        self.ent_uuu_dll.pack(fill="x", padx=15, pady=5)
        self.btn_browse_uuu_dll = ctk.CTkButton(self.uuu_frame, text=self.t("btn_browse"), command=self.browse_uuu)
        self.btn_browse_uuu_dll.pack(anchor="e", padx=15)

        self.btn_save = ctk.CTkButton(self.right_frame, text=self.t("btn_save"), command=self.save_profile_data, fg_color="#0078D7")
        self.btn_save.pack(fill="x", padx=15, pady=(20, 15))

    # ==================================================================
    # Lista de perfiles / selección
    # ==================================================================

    def update_profile_dropdown(self):
        profiles = ModLogic.get_profiles()
        if not profiles:
            self.combo_profiles.configure(values=["---"])
            self.combo_profiles.set("---")
        else:
            self.combo_profiles.configure(values=profiles)
            last = self.cfg.data.get("last_profile")
            if last in profiles:
                self.combo_profiles.set(last)
            else:
                self.combo_profiles.set(profiles[0])
                self.cfg.data["last_profile"] = profiles[0]
                self.cfg.save()
        self.refresh_profile_panel()

    def on_profile_change(self, selection):
        # Guardar lo que hay en los campos del perfil que se abandona,
        # para no perder cambios sin guardar al cambiar de perfil.
        self._persist_profile_fields(self._current_profile)

        if selection != "---":
            self.cfg.data["last_profile"] = selection
            self.cfg.save()
        self.cancel_name_form()
        self.ent_filter.delete(0, "end")
        self.load_mods_list()
        self.refresh_profile_panel()

    def refresh_profile_panel(self):
        prof = self.combo_profiles.get()
        self.lbl_profile_settings_sub.configure(
            text=prof if prof != "---" else self.t("no_profile_panel_hint")
        )
        self.load_profile_data(prof)
        self._current_profile = prof

    def load_mods_list(self):
        # Se actualiza al abrir/cambiar de perfil, al añadir o quitar mods, al
        # cerrar el juego o con "Recargar mods". No hay polling automático.
        prof = self.combo_profiles.get()
        mods = ModLogic.list_mods(prof) if prof != "---" else []
        # Todo lo que no esté en la lista de desactivados (incluidos los mods
        # nuevos) está activado.
        disabled = ModLogic.get_disabled_mods(prof) if prof != "---" else set()

        for row in self._mod_rows.values():
            row.destroy()
        self._mod_rows, self._mod_vars = {}, {}
        self._mod_sizes = dict(mods)
        for name, size in mods:
            var = ctk.BooleanVar(value=(name not in disabled))
            row = ctk.CTkFrame(self.mods_checklist, fg_color="transparent")
            row.delete_btn = ctk.CTkButton(
                row, text="✕", width=28, height=24, fg_color="transparent",
                text_color="gray", hover_color="#842030",
                command=lambda n=name: self.ask_delete_mod(n))
            row.delete_btn.pack(side="right", padx=(4, 4))
            ctk.CTkLabel(row, text=format_size(size), text_color="gray").pack(side="right", padx=(8, 0))
            row.check = ctk.CTkCheckBox(row, text=name, variable=var, command=self.save_mod_selection)
            row.check.pack(side="left", padx=(8, 0))
            self._mod_vars[name], self._mod_rows[name] = var, row
        self._apply_filter()
        self._update_count()

    def _apply_filter(self):
        """Muestra solo los mods que contienen el texto del filtro."""
        text = self.ent_filter.get().strip().lower()
        shown = 0
        self.lbl_empty.pack_forget()
        for row in self._mod_rows.values():
            row.pack_forget()
        for name, row in self._mod_rows.items():
            if text in name.lower():
                row.pack(fill="x", pady=3)
                shown += 1
        if not shown:
            if self._mod_rows:
                key = "no_mods_match"
            else:
                key = "no_mods_hint" if self.combo_profiles.get() != "---" else "err_no_profile"
            self.lbl_empty.configure(text=self.t(key))
            self.lbl_empty.pack(anchor="w", padx=8, pady=8)

    def _update_count(self):
        active = [n for n, v in self._mod_vars.items() if v.get()]
        self.lbl_mods_count.configure(text=self.t(
            "mods_count", active=len(active), total=len(self._mod_vars),
            size=format_size(sum(self._mod_sizes[n] for n in active))) if self._mod_vars else "")

    def set_all_mods(self, value):
        """Activa o desactiva los mods visibles (los que pasan el filtro)."""
        text = self.ent_filter.get().strip().lower()
        for name, var in self._mod_vars.items():
            if text in name.lower():
                var.set(value)
        self.save_mod_selection()

    def save_mod_selection(self):
        self._update_count()
        prof = self.combo_profiles.get()
        if prof == "---":
            return
        # Conservar los desactivados que ahora no están en la carpeta y
        # añadir los que se acaban de desmarcar.
        keep = ModLogic.get_disabled_mods(prof) - set(self._mod_vars)
        off = {name for name, var in self._mod_vars.items() if not var.get()}
        try:
            ModLogic.update_profile_config(prof, disabled_mods=sorted(keep | off))
        except OSError as e:
            self.app.notify("error", self.t("err_save_mods", error=e), title=self.t("err_title"))

    def ask_delete_mod(self, name):
        prof = self.combo_profiles.get()
        self.app.confirm(
            self.t("confirm_delete_mod_msg", name=name),
            on_yes=lambda: self._do_delete_mod(prof, name),
            title=self.t("confirm_delete_mod_title"),
            yes_label=self.t("btn_delete_confirm"),
        )

    def _do_delete_mod(self, prof, name):
        try:
            ModLogic.delete_mod(prof, name)
        except OSError as e:
            self.app.notify("error", self.t("err_delete_mod", name=name, error=e), title=self.t("err_title"))
        else:
            self.app.notify("success", self.t("mod_deleted", name=name))
        self.load_mods_list()

    # ==================================================================
    # Carpeta del perfil / añadir mods
    # ==================================================================

    def open_profile_folder(self):
        prof = self.combo_profiles.get()
        if prof == "---":
            self.app.notify("info", self.t("err_no_profile"), title=self.t("err_launch_title"))
            return
        if not ModLogic.open_profile_folder(prof):
            self.app.notify("error", self.t("err_open_folder"), title=self.t("err_launch_title"))

    def add_mods_dialog(self):
        prof = self.combo_profiles.get()
        if prof == "---":
            self.app.notify("info", self.t("err_no_profile"), title=self.t("err_launch_title"))
            return

        # Selector de archivos del sistema: es el único diálogo que queda,
        # porque es el propio explorador de Windows.
        files = filedialog.askopenfilenames(filetypes=[(self.t("mods_file_type"), "*.pak *.zip")])
        if not files:
            return

        # En otro hilo: los mods pueden pesar varios GB.
        self.app._run_task(
            lambda: ModLogic.add_mods_to_profile(prof, files), self._on_mods_added)

    def _on_mods_added(self, result):
        if isinstance(result, dict):   # error inesperado en el hilo
            added, failed = [], [("", result.get("detail", ""))]
        else:
            added, failed = result
        self.load_mods_list()
        if added:
            self.app.notify("success", self.t("mods_added", count=len(set(added))))
        elif not failed:
            self.app.notify("info", self.t("mods_added_none"))
        if failed:
            names = "\n".join(f"- {name}: {err}" for name, err in failed)
            self.app.notify("warning", self.t("err_copy_mods", files=names), title=self.t("err_launch_title"))

    # ==================================================================
    # Lanzar el juego (sin bloquear la interfaz)
    # ==================================================================

    def play_game(self):
        if self.app.playing:
            # Segundo uso del botón: devolver los mods si la detección falla.
            self.app.confirm(self.t("confirm_restore_msg"), on_yes=self._stop_waiting.set,
                             title=self.t("confirm_restore_title"), yes_label=self.t("btn_restore_yes"),
                             key="game", while_busy=True)
            return
        if self.app.busy:
            self.app.notify("info", self.t("busy"))
            return
        prof = self.combo_profiles.get()
        if prof == "---":
            self.app.notify("info", self.t("err_no_profile"), title=self.t("err_launch_title"))
            return

        if not self._uuu_selection_ok():
            self.app.notify("error", self.t("err_uuu_dll"), title=self.t("err_launch_title"))
            return

        if self._mod_vars and not any(v.get() for v in self._mod_vars.values()):
            self.app.notify("info", self.t("all_mods_disabled"), title=self.t("err_launch_title"))

        # Jugar usa lo que se ve en los campos aunque no se pulsara "Guardar".
        self._persist_profile_fields(prof)

        self.app.playing = True
        self.app.set_busy(True)
        self._stop_waiting = threading.Event()
        threading.Thread(target=self._launch_worker, args=(prof, self._stop_waiting), daemon=True).start()
        self._poll_launch_result()
        # Minimizar (no esconder) el launcher mientras se juega, salvo que el
        # lanzamiento falle al momento.
        self.after(1500, lambda: self.app.playing and self.app.iconify())

    def _launch_worker(self, profile_name, stop):
        self._result_queue.put(ModLogic.launch_game(profile_name, stop))   # nunca lanza excepciones

    def _poll_launch_result(self):
        try:
            result = self._result_queue.get_nowait()
        except queue.Empty:
            self.after(200, self._poll_launch_result)
            return
        self._on_game_closed(result)

    def _on_game_closed(self, result):
        self.app.playing = False
        self.app.set_busy(False)
        self.app.banner.resolve("game")
        self.app.deiconify()
        self.load_mods_list()

        if not result["success"]:
            self.app.notify("error", self._describe_error(result), title=self.t("err_launch_title"))
        if result["warning"]:
            self.app.notify("warning", self.t(result["warning"]), title="UUU")
        failed = dict(result["failed_in"] + result["failed_out"])
        if failed:
            names = "\n".join(f"- {name}: {err}" for name, err in list(failed.items())[:8])
            self.app.notify("warning", self.t("err_partial_move", files=names), title=self.t("err_launch_title"))

    def refresh_busy(self):
        """Bloquea o desbloquea los controles según app.busy."""
        busy, playing = self.app.busy, self.app.playing
        state = "disabled" if busy else "normal"
        for w in (self.combo_profiles, self.btn_new_profile, self.btn_rename_profile,
                  self.btn_delete_profile, self.btn_new_ok, self.btn_add_mods,
                  self.btn_refresh_mods, self.btn_all, self.btn_none, self.btn_save):
            w.configure(state=state)
        for row in self._mod_rows.values():
            row.check.configure(state=state)
            row.delete_btn.configure(state=state)
        # Mientras se juega, el botón sirve para devolver los mods a mano.
        self.btn_play.configure(
            state="normal" if playing or not busy else "disabled",
            text=self.t("btn_restore_now" if playing else "play"),
            fg_color="#8a6d1a" if playing else "#28a745",
            hover_color="#6b5412" if playing else "#218838")

    def _describe_error(self, result):
        err = result.get("error") or ""
        if err == "missing_paths":
            return self.t("err_fields")
        if err == "pending_state":
            return self.t("err_pending_state")
        if err == "exe_not_found":
            return self.t("err_exe_missing")
        if err == "paks_not_found":
            return self.t("err_paks_missing")
        return self.t("err_launch_generic", error=err)

    # ==================================================================
    # Gestión de perfiles: Nuevo / Eliminar / Guardar (todo en pantalla)
    # ==================================================================

    def _show_name_form(self, renaming=None):
        """Muestra el formulario de nombre dentro del panel de perfiles."""
        self._renaming = renaming
        self.btn_new_ok.configure(text=self.t("rename_ok" if renaming else "btn_create"))
        self.new_row.pack(fill="x", padx=15, pady=(0, 10), after=self.prof_row)
        self.ent_new_name.delete(0, "end")
        self.ent_new_name.focus_set()
        if renaming:
            self.ent_new_name.insert(0, renaming)
            self.ent_new_name.select_range(0, "end")

    def start_new_profile(self):
        self._show_name_form()

    def start_rename_profile(self):
        prof = self.combo_profiles.get()
        if prof == "---":
            self.app.notify("info", self.t("err_no_profile"))
            return
        self._show_name_form(renaming=prof)

    def cancel_name_form(self):
        self._renaming = None
        self.new_row.pack_forget()
        self.ent_new_name.delete(0, "end")

    def submit_name_form(self):
        raw = self.ent_new_name.get()
        if not raw.strip() or self.app.busy:
            return  # nada escrito: el formulario sigue abierto
        name = ModLogic.clean_profile_name(raw)
        if not name:
            self.app.notify("error", self.t("invalid_profile_name"), title=self.t("err_title"))
            return
        old = self._renaming
        if name == old:
            self.cancel_name_form()
            return

        self.persist()  # no perder cambios del perfil que se deja o se renombra
        try:
            if old:
                ModLogic.rename_profile(old, name)
            else:
                ModLogic.create_profile(name)
        except FileExistsError:
            self.app.notify("error", self.t("err_exists"), title=self.t("err_title"))
            return
        except OSError as e:
            log.error("Profile create/rename failed: %s", e)
            self.app.notify("error", self.t("err_rename", error=e) if old else str(e), title=self.t("err_title"))
            return

        self.cancel_name_form()
        self.cfg.data["last_profile"] = name
        self.cfg.save()
        self.update_profile_dropdown()  # selecciona el perfil y refresca el panel derecho
        self.load_mods_list()
        self.app.notify("success", self.t("profile_renamed" if old else "profile_created", name=name))

    def delete_selected_profile(self):
        prof = self.combo_profiles.get()
        if prof == "---":
            return
        # Confirmación dentro de la ventana, en vez de un cuadro emergente.
        self.app.confirm(
            self.t("confirm_delete_msg", name=prof),
            on_yes=lambda: self._do_delete_profile(prof),
            title=self.t("confirm_delete_title"),
            yes_label=self.t("btn_delete_confirm"),
        )

    def _do_delete_profile(self, prof):
        try:
            ModLogic.delete_profile(prof)
        except OSError as e:
            log.error("Profile delete failed: %s", e)
            self.app.notify("error", self.t("err_delete_profile", error=e), title=self.t("err_title"))
            self.load_mods_list()
            return

        if self.cfg.data.get("last_profile") == prof:
            self.cfg.data["last_profile"] = ""
            self.cfg.save()
        if self._current_profile == prof:
            self._current_profile = None  # ya no existe: no intentar guardar sus campos

        self.cancel_name_form()
        self.update_profile_dropdown()
        self.load_mods_list()
        self.app.notify("success", self.t("profile_deleted", name=prof))

    def _update_uuu_visibility(self):
        """Muestra el panel de configuración del UUU solo si está activado."""
        if self.chk_uuu_var.get():
            if not self.uuu_frame.winfo_ismapped():
                self.uuu_frame.pack(fill="x", after=self.chk_uuu)
        else:
            self.uuu_frame.pack_forget()

    def load_profile_data(self, profile_name):
        for ent in (self.ent_exe, self.ent_paks, self.ent_uuu_dll):
            ent.delete(0, 'end')
        self.chk_uuu_var.set(False)

        if profile_name == "---":
            self._update_uuu_visibility()
            return

        cfg = ModLogic.load_profile_config(profile_name)
        for ent, key in ((self.ent_exe, "exe_path"), (self.ent_paks, "paks_path"), (self.ent_uuu_dll, "uuu_dll_path")):
            ent.insert(0, str(cfg.get(key) or ""))
            ent.xview_moveto(1)   # que se vea el final de la ruta, que es lo útil
        self.chk_uuu_var.set(bool(cfg.get("use_uuu", False)))
        self._update_uuu_visibility()

    def save_profile_data(self):
        prof = self.combo_profiles.get()
        if prof == "---":
            self.app.notify("info", self.t("err_no_profile"), title=self.t("err_launch_title"))
            return

        if not self._path_in(self.ent_exe) or not self._path_in(self.ent_paks):
            self.app.notify("error", self.t("err_fields"), title=self.t("err_title"))
            return

        if not self._uuu_selection_ok():
            self.app.notify("error", self.t("err_uuu_dll"), title=self.t("err_title"))
            return

        if self._persist_profile_fields(prof):
            self._flash_save_button()

    def _uuu_selection_ok(self):
        """True si el UUU está desactivado, o si está activado y se ha
        seleccionado su .exe o su .dll (el launcher no lo incluye)."""
        if not self.chk_uuu_var.get():
            return True
        path = self._path_in(self.ent_uuu_dll)
        return os.path.isfile(path) and path.lower().endswith((".exe", ".dll"))

    def persist(self):
        """Guarda los campos del perfil visible (al cambiar de pantalla o cerrar)."""
        self._persist_profile_fields(self._current_profile)

    def _persist_profile_fields(self, profile_name):
        """
        Escribe en el perfil lo que hay ahora en los campos, sin validar y
        sin avisos. Se ejecuta al cambiar de perfil, al jugar, al abrir
        Ajustes y al cerrar la app, para no perder cambios aunque no se
        pulsara "Guardar".
        """
        if not profile_name or profile_name == "---":
            return False
        if not os.path.isdir(ModLogic.get_profile_paths(profile_name)["prof_dir"]):
            return False  # el perfil se eliminó desde que se seleccionó
        try:
            ModLogic.update_profile_config(
                profile_name,
                exe_path=self._path_in(self.ent_exe),
                paks_path=self._path_in(self.ent_paks),
                use_uuu=bool(self.chk_uuu_var.get()),
                uuu_dll_path=self._path_in(self.ent_uuu_dll),
            )
            return True
        except OSError as e:
            log.error("Could not save profile: %s", e)
            self.app.notify("error", self.t("err_save_profile", error=e), title=self.t("err_title"))
            return False

    @staticmethod
    def _path_in(entry):
        # "Copiar como ruta de acceso" de Windows añade comillas.
        return entry.get().strip().strip('"').strip()

    def _flash_save_button(self):
        self.btn_save.configure(text="✓")
        self.after(1200, lambda: self.btn_save.configure(text=self.t("btn_save")))

    # Selectores de archivos/carpetas del sistema (explorador de Windows).

    @staticmethod
    def _set_entry(entry, path):
        entry.delete(0, 'end')
        entry.insert(0, os.path.normpath(path))
        entry.xview_moveto(1)

    def browse_exe(self):
        path = filedialog.askopenfilename(filetypes=[("Executable", "*.exe")])
        if not path:
            return
        self._set_entry(self.ent_exe, path)
        # Rellenar la carpeta Paks sola, sin pisar una que ya sea válida.
        if not os.path.isdir(self._path_in(self.ent_paks)):
            paks = ModLogic.detect_paks_folder(path)
            if paks:
                self._set_entry(self.ent_paks, paks)
                self.app.notify("success", self.t("paks_detected", path=paks))

    def browse_paks(self):
        path = filedialog.askdirectory()
        if path:
            self._set_entry(self.ent_paks, ModLogic.normalize_paks(path))

    def browse_uuu(self):
        path = filedialog.askopenfilename(filetypes=[("UUU (.exe, .dll)", "*.exe *.dll")])
        if path:
            self._set_entry(self.ent_uuu_dll, path)

    # ==================================================================
    # Idioma
    # ==================================================================

    def apply_language(self):
        t = self.t
        self.lbl_profile.configure(text=t("profile"))
        self.lbl_mods.configure(text=t("mods_list"))
        self.btn_play.configure(text=t("play"))
        self.btn_open_folder.configure(text=t("btn_open_folder"))
        self.btn_add_mods.configure(text=t("btn_add_mods"))
        self.btn_refresh_mods.configure(text=t("btn_refresh_mods"))
        self.lbl_mod_hint.configure(text=t("mods_selection_hint"))
        self.btn_new_profile.configure(text=t("btn_new"))
        self.btn_delete_profile.configure(text=t("btn_delete"))
        self.btn_new_ok.configure(text=t("rename_ok" if self._renaming else "btn_create"))
        self.btn_rename_profile.configure(text=t("btn_rename"))
        self.btn_all.configure(text=t("btn_all"))
        self.btn_none.configure(text=t("btn_none"))
        self.ent_filter.configure(placeholder_text=t("filter_placeholder"))
        self.btn_new_cancel.configure(text=t("btn_cancel"))
        self.ent_new_name.configure(placeholder_text=t("new_prof_placeholder"))
        self.lbl_profile_settings.configure(text=t("cfg_title"))
        self.lbl_cfg_exe.configure(text=t("cfg_exe"))
        self.lbl_cfg_paks.configure(text=t("cfg_paks"))
        self.btn_browse_exe.configure(text=t("btn_browse"))
        self.btn_browse_paks.configure(text=t("btn_browse"))
        self.btn_save.configure(text=t("btn_save"))
        self.chk_uuu.configure(text=t("cfg_uuu"))
        self.lbl_cfg_uuu_dll.configure(text=t("cfg_uuu_dll"))
        self.btn_browse_uuu_dll.configure(text=t("btn_browse"))
        self.refresh_profile_panel()
        self.load_mods_list()
