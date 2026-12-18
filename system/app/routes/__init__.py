"""All web routes, one file per section (same blueprint "main", so url_for names
stay "main.<function>"). A new feature goes in its section file, or a new file
listed below; screens.py builds each screen's data."""
from .base import bp  # noqa: F401
from . import core, sync, suppliers, settings, cheques, filing, marketing, lists, insurance, orders, admin, screens  # noqa: F401,E402
from .orders import _supply, _cut, req_state  # noqa: F401,E402  (used by staff.py)
from .suppliers import note_kinds  # noqa: F401,E402  (Jinja global)
