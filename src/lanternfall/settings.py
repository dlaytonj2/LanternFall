"""Player settings. AI assist is on by default (Dennis's choice)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Settings:
    ai_assist: bool = True
    teletype: bool = True  # print text at a gentle teletype pace
    teletype_cps: int = 400  # characters per second
