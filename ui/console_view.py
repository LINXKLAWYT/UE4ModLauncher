"""Pantalla de la consola: envía comandos al juego abierto y muestra la respuesta."""
import customtkinter as ctk

from ui import theme

QUICK = ["stat fps", "ToggleDebugCamera", "god", "fly", "ghost", "walk", "slomo 0.3", "slomo 1",
         "HighResShot 1920x1080"]


class ConsoleView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.session = None
        self.ready = False
        self._history, self._history_pos = [], 0

        card = ctk.CTkFrame(self, **theme.CARD)
        card.pack(fill="both", expand=True)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        self.lbl_title = ctk.CTkLabel(head, text="", font=theme.font(18, bold=True))
        self.lbl_title.pack(side="left")
        self.lbl_status = ctk.CTkLabel(head, text="", corner_radius=10, fg_color=theme.SURFACE_2, padx=8)
        self.lbl_status.pack(side="right")
        self.lbl_hint = ctk.CTkLabel(card, text="", text_color=theme.MUTED, justify="left", anchor="w", wraplength=820)
        self.lbl_hint.pack(fill="x", padx=20, pady=(0, 10))

        self.output = ctk.CTkTextbox(card, font=theme.font(13, mono=True), wrap="word", state="disabled")
        self.output.pack(fill="both", expand=True, padx=20)
        for tag, color in (("cmd", theme.ACCENT), ("value", theme.OK), ("err", theme.DANGER), ("info", theme.MUTED)):
            self.output.tag_config(tag, foreground=color)

        self.quick = ctk.CTkFrame(card, fg_color="transparent")
        self.quick.pack(fill="x", padx=16, pady=(10, 0))
        self._quick_buttons = []
        for text in QUICK:
            b = ctk.CTkButton(self.quick, text=text, height=26, width=10, font=theme.font(12, mono=True),
                              command=lambda c=text: self.submit(c), **theme.GHOST)
            b.pack(side="left", padx=(4, 0))
            self._quick_buttons.append(b)

        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(10, 18))
        self.entry = ctk.CTkEntry(row, height=38, font=theme.font(14, mono=True))
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.submit())
        self.entry.bind("<Up>", lambda e: self._browse_history(-1))
        self.entry.bind("<Down>", lambda e: self._browse_history(1))
        self.btn_send = ctk.CTkButton(row, text="", height=38, width=100, command=self.submit, **theme.PRIMARY)
        self.btn_send.pack(side="left", padx=(8, 0))
        self.apply_language()

    def apply_language(self):
        t = self.app.cfg.get_text
        self.lbl_title.configure(text=t("console_title"))
        self.btn_send.configure(text=t("console_send"))
        self._refresh()

    def _refresh(self):
        t = self.app.cfg.get_text
        if self.ready:
            key, color = "console_connected", theme.OK
        elif self.session:
            key, color = "console_waiting", theme.ACCENT
        else:
            key, color = "console_offline", theme.MUTED
        self.lbl_status.configure(text=t(key), text_color=color)
        self.lbl_hint.configure(text=t("console_hint_playing", key=self.session.key) if self.session else t("console_hint"))
        state = "normal" if self.ready else "disabled"
        for w in [self.entry, self.btn_send] + self._quick_buttons:
            w.configure(state=state)

    # ------------------------------------------------------------------

    def attach(self, session):
        """El juego se está abriendo con nuestra consola."""
        self.session, self.ready = session, False
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")
        self.write("info", self.app.cfg.get_text("console_starting"))
        self._refresh()
        self._poll()

    def detach(self):
        if self.session:
            self.session, self.ready = None, False
            self.write("info", self.app.cfg.get_text("console_closed"))
            self._refresh()

    def _poll(self):
        if not self.session:
            return
        for kind, text in self.session.read():
            self._on_message(kind, text)
        self.after(200, self._poll)

    def _on_message(self, kind, text):
        t = self.app.cfg.get_text
        if kind == "info":
            if text == "ready":
                self.ready = True
                self._refresh()
            key = {"loaded": "console_loaded", "console": "console_key_ready", "ready": "console_ready"}.get(text)
            if key:
                self.write("info", t(key, key=self.session.key))
        elif kind == "cmd":
            self.write("cmd", "> " + text)
        elif kind == "value":
            name, _, value = text.partition("\t")
            # El motor devuelve 0 tanto si vale 0 como si no existe.
            self.write("value", f"  {name} = {value}" + (f"  {t('console_zero')}" if value == "0" else ""))
        else:
            self.write(kind, "  " + text)

    def write(self, tag, text):
        self.output.configure(state="normal")
        self.output.insert("end", text + "\n", tag)
        if int(self.output.index("end-1c").split(".")[0]) > 1000:
            self.output.delete("1.0", "200.0")
        self.output.configure(state="disabled")
        self.output.see("end")

    def submit(self, command=None):
        text = (command or self.entry.get()).strip()
        if not text or not self.ready:
            return
        try:
            self.session.send(text)
        except OSError as e:
            self.write("err", str(e))
            return
        if command is None:
            self.entry.delete(0, "end")
        if not self._history or self._history[-1] != text:
            self._history.append(text)
        self._history_pos = len(self._history)

    def _browse_history(self, step):
        if self._history:
            self._history_pos = max(0, min(len(self._history), self._history_pos + step))
            self.entry.delete(0, "end")
            if self._history_pos < len(self._history):
                self.entry.insert(0, self._history[self._history_pos])
        return "break"
