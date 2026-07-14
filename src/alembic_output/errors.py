"""How a pure module reports a problem that is the user's to fix.

Raising this instead of exiting is what lets the logic modules stay free of typer: the CLI
catches it at the boundary and turns it into a one-line message. Anything else escaping is
a bug in us, and should look like one — a traceback.
"""

from __future__ import annotations


class Error(Exception):
    pass
