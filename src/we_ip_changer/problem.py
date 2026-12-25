"""A report about a problem, as a new issue on GitHub that the user reads and sends themselves.

The program sends nothing: it only makes a link. Everything in it has been cleaned first.
"""

import platform
import urllib.parse

from we_ip_changer import __version__, privacy, updates
from we_ip_changer.i18n import text

MOST = 6000  # characters of the finished link; GitHub refuses much longer ones


def report(steps, router):
    """The text for GitHub, also to copy. `steps` are the lines on the screen."""
    system = f"{platform.system()} {platform.release()}, Python {platform.python_version()}"
    lines = privacy.clean("\n".join(steps)) or "-"
    question = text("problem_what")
    return f"{question}\n\n\n---\nWE IP Changer {__version__} · {router} · {system}\n\n```text\n{lines}\n```\n"


def link(body):
    """The page for a new issue. The oldest steps are left out when it would be too long."""
    head, fence, steps = body.partition("```text\n")
    kept = steps.splitlines(keepends=True)
    while True:
        query = urllib.parse.urlencode({"title": text("problem_title"), "body": head + fence + "".join(kept)},
                                       quote_via=urllib.parse.quote)  # fmt: skip
        if len(query) <= MOST or len(kept) <= 1:
            return f"{updates.PAGE}/issues/new?{query}"
        del kept[0]
