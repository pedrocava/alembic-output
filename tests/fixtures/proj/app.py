"""Stand-in for the target project's own code.

Migrations import from here, which is the whole reason the probe has to run under the
target project's interpreter rather than an isolated one.
"""

import sqlalchemy as sa


class GUID(sa.types.TypeDecorator):
    impl = sa.String(36)
    cache_ok = True


STATUSES = ("active", "suspended", "banned")
