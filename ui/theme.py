"""Colores y estilo de la app (los mismos que la web). Un único sitio que tocar."""
import customtkinter as ctk

BG = "#0b0d11"
SURFACE = "#141821"
SURFACE_2 = "#1c2330"
LINE = "#2a3342"
INK = "#eef1f6"
MUTED = "#8d96a8"
ACCENT = "#e8a33d"
ACCENT_HOVER = "#f2b457"
ACCENT_INK = "#1a1206"
OK = "#3ecf8e"
DANGER = "#e5646e"
DANGER_BG = "#3a1b20"

# Estilos de botón: ctk.CTkButton(master, **theme.GHOST)
PRIMARY = dict(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ACCENT_INK,
               text_color_disabled="#6b5a3a")
GHOST = dict(fg_color=SURFACE_2, hover_color=LINE, text_color=INK, text_color_disabled="#5a6374")
QUIET = dict(fg_color="transparent", hover_color=SURFACE_2, text_color=MUTED, text_color_disabled="#5a6374")
DANGER_BTN = dict(fg_color=DANGER_BG, hover_color="#54252c", text_color=DANGER, text_color_disabled="#7a4a50")
CARD = dict(fg_color=SURFACE, corner_radius=12, border_width=1, border_color=LINE)


def apply():
    """Debe llamarse antes de crear ningún widget."""
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    changes = {
        "CTk": dict(fg_color=BG),
        "CTkFrame": dict(fg_color=SURFACE, top_fg_color=SURFACE, border_color=LINE, corner_radius=12),
        "CTkButton": dict(corner_radius=8, **GHOST),
        "CTkLabel": dict(text_color=INK),
        "CTkEntry": dict(corner_radius=8, border_width=1, fg_color=BG, border_color=LINE,
                         text_color=INK, placeholder_text_color="#667084"),
        "CTkSwitch": dict(fg_color=LINE, progress_color=ACCENT, button_color="#ffffff",
                          button_hover_color="#ffffff", text_color=INK, text_color_disabled="#667084"),
        "CTkOptionMenu": dict(corner_radius=8, fg_color=SURFACE_2, button_color=SURFACE_2,
                              button_hover_color=LINE, text_color=INK, text_color_disabled="#5a6374"),
        "CTkSegmentedButton": dict(corner_radius=8, fg_color=BG, selected_color="#8a5f1e",
                                   selected_hover_color="#9c6d26", unselected_color=BG,
                                   unselected_hover_color=SURFACE_2, text_color=INK),
        "CTkTextbox": dict(corner_radius=8, border_width=1, fg_color=BG, border_color=LINE, text_color=INK,
                           scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED),
        "CTkScrollbar": dict(button_color=LINE, button_hover_color=MUTED),
        "DropdownMenu": dict(fg_color=SURFACE_2, hover_color=LINE, text_color=INK),
    }
    for widget, values in changes.items():
        ctk.ThemeManager.theme[widget].update(
            {k: ([v, v] if isinstance(v, str) and v != "transparent" else v) for k, v in values.items()})


def font(size=13, bold=False, mono=False):
    return ctk.CTkFont(family="Consolas" if mono else "Segoe UI", size=size, weight="bold" if bold else "normal")
