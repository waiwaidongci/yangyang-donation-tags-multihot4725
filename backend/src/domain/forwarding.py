"""Alias module for the group-forwarding rules.

Canonical implementation: :mod:`src.groupforward`; domain facade:
:mod:`src.domain.group_forward`.
"""
from src.domain.group_forward import *  # noqa: F401,F403
from src.domain.group_forward import (  # noqa: F401
    GroupForwardService,
    SignOffLedger,
    plan_station_forwarding,
    stable_partners,
)
