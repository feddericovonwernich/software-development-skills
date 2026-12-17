"""Schedule: the factory-level ownership lock and which tickets may run side by side.

Other packages use this API, never the modules behind it.
"""
from .records import parse_owner
