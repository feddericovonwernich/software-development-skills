"""GateRound: one review round of one gate, its seats, verdicts and the routes to fill them.

Other packages use this API, never the modules behind it.
"""
from .model import admit_contextual, contextual_route, latest_seats
