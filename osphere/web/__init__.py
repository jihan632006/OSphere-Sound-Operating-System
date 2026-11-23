"""Local web dashboard for OSphere (stdlib only, loopback by default)."""

from osphere.web.dashboard import DashboardController, PendingCommand
from osphere.web.hub import EventHub, TurnRecord
from osphere.web.server import DashboardServer

__all__ = [
    "DashboardController",
    "DashboardServer",
    "EventHub",
    "PendingCommand",
    "TurnRecord",
]
