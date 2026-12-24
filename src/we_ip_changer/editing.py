"""Keys that work whatever the keyboard language is, and a right-click menu.

Tk looks for the letters v, c, x and a. With an Arabic keyboard those keys send other
letters, so here the key itself is recognised.
"""

import sys
import tkinter as tk

PASTE, COPY, CUT, ALL = "<<Paste>>", "<<Copy>>", "<<Cut>>", "<<SelectAll>>"
KEYS = {0x56: PASTE, 0x43: COPY, 0x58: CUT, 0x41: ALL}  # Windows' numbers for V, C, X and A
# Bigger, smaller and normal text: next to Backspace, and on the number pad.
ZOOM = {0xBB: 1, 0x6B: 1, 0xBD: -1, 0x6D: -1, 0x30: 0, 0x60: 0}
ZOOM_NAMES = {"plus": 1, "equal": 1, "KP_Add": 1, "minus": -1, "underscore": -1,
              "KP_Subtract": -1, "0": 0, "KP_0": 0}  # fmt: skip
NOTCH = 120  # what one step of a mouse wheel counts
ALT = 0x20000  # AltGr counts as Ctrl+Alt and types characters
# Direction marks that chats and web pages add; in a password they would be wrong characters.
INVISIBLE = dict.fromkeys([*range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF])


def clean(value):
    """The first line with something in it, without anything that cannot be seen."""
    lines = (line.strip() for line in value.translate(INVISIBLE).splitlines())
    return next((line for line in lines if line), "")


def clipboard(widget):
    try:
        return clean(widget.clipboard_get())
    except tk.TclError:  # empty, or a picture
        return ""


def paste(entry):
    if entry.selection_present():
        entry.delete("sel.first", "sel.last")
    entry.insert("insert", clipboard(entry))
    entry.xview("insert")


def replace(entry):
    """Paste over everything that is in the field. False when there is nothing to paste."""
    if not clipboard(entry):
        return False
    entry.delete(0, "end")
    paste(entry)
    return True


def menu_for(widget, text, look):
    """What a right click offers here."""
    field = isinstance(widget, tk.Entry)
    typing = field and widget["state"] == "normal"
    chosen = widget.selection_present() if field else bool(widget.tag_ranges("sel"))
    readable = chosen and not (field and widget["show"])  # a hidden password stays hidden
    menu = tk.Menu(widget, tearoff=False, bd=0, **look)
    items = [("edit_copy", COPY, readable), ("edit_all", ALL, True)]
    if typing:
        items = [("edit_paste", PASTE, bool(clipboard(widget))), ("edit_cut", CUT, readable), *items]
    for key, event, usable in items:
        menu.add_command(label=text(key), state="normal" if usable else "disabled",
                         command=lambda event=event: widget.event_generate(event))  # fmt: skip
    return menu


def on_zoom(root, action):
    """Calls `action` with 1 for bigger, -1 for smaller and 0 for the normal size."""
    turned = 0

    def by_key(event):
        known, key = (ZOOM, event.keycode) if sys.platform == "win32" else (ZOOM_NAMES, event.keysym)
        if key in known and not event.state & ALT:
            action(known[key])

    def by_wheel(event):
        nonlocal turned
        turned += event.delta  # fine wheels send small parts of a step
        steps = int(turned / NOTCH)
        turned -= steps * NOTCH
        for _ in range(abs(steps)):
            action(1 if steps > 0 else -1)

    root.bind_all("<Control-KeyPress>", by_key)
    root.bind_all("<Control-MouseWheel>", by_wheel)


def install(root, text, look):
    """For every field and text of this program. `look()` gives the colours and font."""

    def by_key(event):
        if sys.platform == "win32" and event.keycode in KEYS and not event.state & ALT:
            event.widget.event_generate(KEYS[event.keycode])

    def by_mouse(event):
        event.widget.focus_set()
        menu = menu_for(event.widget, text, look())
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    for kind in ("Entry", "Text"):
        # Tk prefers its own binding for Ctrl+V; this one gets only what Tk did not recognise.
        root.bind_class(kind, "<Control-KeyPress>", by_key)
        root.bind_class(kind, "<Button-3>", by_mouse)
    root.bind_class("Entry", PASTE, lambda event: paste(event.widget))
