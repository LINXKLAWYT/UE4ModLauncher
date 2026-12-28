"""
Barra de avisos dentro de la ventana.

Sustituye a los cuadros emergentes (messagebox): los mensajes de info,
éxito, advertencia y error, y las preguntas de confirmación ("¿Eliminar
perfil?", "¿Descargar actualización?"), se muestran en una franja encima del
contenido, sin abrir ninguna ventana aparte.

Solo se debe usar desde el hilo principal de Tk.
"""
import customtkinter as ctk

from ui import theme

KIND_COLORS = {      # fondo, borde y botón de cerrar
    "info": ("#152338", "#2f5f9e"),
    "success": ("#12291f", "#2f8f63"),
    "warning": ("#2e2412", "#a87a2c"),
    "error": (theme.DANGER_BG, "#a8434d"),
    "question": (theme.SURFACE_2, theme.ACCENT),
}
# Los avisos informativos se quitan solos; errores, advertencias y
# preguntas se quedan hasta que el usuario responda o los cierre.
AUTO_DISMISS_MS = {"info": 6000, "success": 4000}


class NotificationBar(ctk.CTkFrame):
    def __init__(self, master, before):
        super().__init__(master, corner_radius=10, border_width=1)
        self._before = before      # widget encima del cual se coloca la barra
        self._queue = []
        self._current = None
        self._timer = None

        self._buttons = ctk.CTkFrame(self, fg_color="transparent")
        self._buttons.pack(side="right", padx=(0, 10), pady=8)

        self._text_col = ctk.CTkFrame(self, fg_color="transparent")
        self._text_col.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=8)

        self._title = ctk.CTkLabel(
            self._text_col, text="", anchor="w", justify="left",
            text_color="white", font=ctk.CTkFont(size=13, weight="bold"))
        self._msg = ctk.CTkLabel(
            self._text_col, text="", anchor="w", justify="left",
            text_color="white", wraplength=620)
        self._buttons.bind("<Configure>", self._fit_text)
        self.bind("<Configure>", self._fit_text)

    def _fit_text(self, _event=None):
        """Ajusta el salto de línea al ancho que dejan los botones."""
        scale = ctk.ScalingTracker.get_window_scaling(self)
        free = int((self.winfo_width() - self._buttons.winfo_width()) / scale) - 60
        if free > 150 and free != self._msg.cget("wraplength"):
            self._msg.configure(wraplength=free)

    # ------------------------------------------------------------------

    def push(self, kind, text, title="", actions=None, sticky=False, key=None):
        """
        kind:    "info" | "success" | "warning" | "error" | "question"
        actions: lista de (texto_botón, callback_o_None). Al pulsar uno se
                 cierra el aviso y luego se ejecuta su callback.
        sticky:  True = no se quita solo aunque sea info/success.
        key:     etiqueta opcional para poder retirar el aviso después con
                 resolve(key) (p. ej. el "migrando…" cuando termina).
        """
        item = {"kind": kind, "text": text, "title": title,
                "actions": actions or [], "sticky": sticky, "key": key}
        cur = self._current
        # El mismo aviso repetido (p. ej. pulsar dos veces) no se acumula.
        if any(i["text"] == text and i["kind"] == kind for i in self._queue):
            return
        if cur is not None and cur["text"] == text and cur["kind"] == kind:
            self._show(item)
            return
        if kind == "question" and cur is not None:
            # Una pregunta responde a algo que el usuario acaba de pulsar:
            # se muestra ya. El aviso que había vuelve después, salvo que
            # fuera otra pregunta (queda anulada) o uno pasajero.
            if cur["kind"] != "question" and (cur["sticky"] or cur["actions"] or cur["kind"] not in AUTO_DISMISS_MS):
                self._queue.insert(0, cur)
            self._show(item)
            return
        replaceable = (cur is not None and cur["kind"] in AUTO_DISMISS_MS
                       and not cur["sticky"] and not cur["actions"])
        if cur is None or replaceable:
            self._show(item)
        else:
            self._queue.append(item)

    def resolve(self, key):
        """Retira el aviso con esa clave (esté mostrándose o en cola)."""
        if key is None:
            return
        self._queue = [i for i in self._queue if i.get("key") != key]
        if self._current is not None and self._current.get("key") == key:
            self.dismiss()

    def dismiss(self):
        self._cancel_timer()
        self._current = None
        if self._queue:
            self._show(self._queue.pop(0))
        else:
            self.pack_forget()

    # ------------------------------------------------------------------

    def _show(self, item):
        self._cancel_timer()
        self._current = item
        kind = item["kind"]
        background, border = KIND_COLORS.get(kind, KIND_COLORS["info"])
        self.configure(fg_color=background, border_color=border)

        self._title.pack_forget()
        self._msg.pack_forget()
        if item["title"]:
            self._title.configure(text=item["title"])
            self._title.pack(anchor="w")
        self._msg.configure(text=item["text"])
        self._msg.pack(anchor="w")

        for child in self._buttons.winfo_children():
            child.destroy()
        if item["actions"]:
            for i, (label, callback) in enumerate(item["actions"]):
                ctk.CTkButton(
                    self._buttons, text=label, width=90, height=28,
                    command=lambda cb=callback: self._on_action(cb),
                    **(theme.PRIMARY if i == 0 else theme.GHOST),
                ).pack(side="left", padx=(6, 0))
        else:
            ctk.CTkButton(
                self._buttons, text="✕", width=30, height=28,
                fg_color="transparent", hover_color=border,
                command=self.dismiss,
            ).pack()

        self.pack(fill="x", padx=20, pady=(0, 10), before=self._before)

        ms = AUTO_DISMISS_MS.get(kind)
        if ms and not item["sticky"] and not item["actions"]:
            self._timer = self.after(ms, self.dismiss)

    def _on_action(self, callback):
        self.dismiss()          # primero cerrar, por si el callback lanza otro aviso
        if callback is not None:
            callback()

    def _cancel_timer(self):
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except Exception:
                pass
            self._timer = None
