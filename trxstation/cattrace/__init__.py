# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Traceur CAT (« traceur Hamlib ») : capture en lecture seule des échanges avec rigctld, décodage, anomalies, traces
figées. Cahier des charges : docs/trace-cat-cahier-des-charges.md (lot T1 : capture côté station, rien d'affiché)."""
from __future__ import annotations

from .tracer import ORIGIN, CatTracer, origin, set_task_origin

__all__ = ["CatTracer", "ORIGIN", "origin", "set_task_origin"]
