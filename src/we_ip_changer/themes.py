"""The colours of the window. Only what is neutral changes with the theme: the colours that say
something, like red for a cut or purple for this computer, mean the same in all of them."""

MEANING = {
    "good": "#34d399", "warn": "#fbbf24", "bad": "#f87171", "main": "#047857", "stop": "#b91c1c",
}  # fmt: skip
THEMES = {
    "navy": {
        "back": "#0b1020", "card": "#141c30", "line": "#24304d", "text": "#e8edf7", "dim": "#93a0ba",
        "title": "#2dd4ee", "plain": "#2b3a55", "off": "#161f33", "off_text": "#7886a3",
    },
    "charcoal": {
        "back": "#111214", "card": "#1b1d20", "line": "#33373d", "text": "#eceef0", "dim": "#a4a9b0",
        "title": "#8fd3e8", "plain": "#3a3f46", "off": "#1f2125", "off_text": "#868c95",
    },
    "green": {
        "back": "#08120e", "card": "#0f1e18", "line": "#414d48", "text": "#e6f2ec", "dim": "#93ada1",
        "title": "#5eead4", "plain": "#2a453a", "off": "#12241d", "off_text": "#779587",
    },
}  # fmt: skip


def colors(name):
    return THEMES[name] | MEANING
