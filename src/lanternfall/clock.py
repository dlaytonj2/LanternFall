"""Game time: what the clock, the tide, the sky and the fog are doing.

Everything is derived from the number of turns taken, so saves need no
extra clock state and the same turn always means the same weather.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Clock

# Flags the clock owns. The engine replaces these every turn.
CLOCK_FLAGS = frozenset({
    "tide_low", "tide_high", "tide_rising", "tide_falling",
    "night", "day", "fog", "clear",
})


@dataclass(frozen=True)
class Moment:
    minute: int  # minutes since midnight on day one (may exceed 1440)
    tide: str  # low, rising, high or falling
    minutes_to_low: int
    minutes_to_high: int
    night: bool
    fog: bool

    @property
    def clock_time(self) -> str:
        m = self.minute % 1440
        return f"{m // 60:02d}:{m % 60:02d}"

    @property
    def flags(self) -> set[str]:
        flags = {f"tide_{self.tide}", "night" if self.night else "day", "fog" if self.fog else "clear"}
        # Low and high water are also part of a rising or falling tide.
        if self.tide in ("low", "high"):
            flags.add("tide_rising" if self.minutes_to_high < self.minutes_to_low else "tide_falling")
        return flags

    def spoken_time(self) -> str:
        m = self.minute % 1440
        hour, minute = divmod(m, 60)
        minute = 5 * round(minute / 5)
        if minute == 60:
            hour, minute = (hour + 1) % 24, 0
        h12 = hour % 12 or 12
        part = (
            "at night" if hour < 5 or hour >= 21
            else "in the morning" if hour < 12
            else "in the afternoon" if hour < 18
            else "in the evening"
        )
        if minute == 0:
            return f"{h12} o'clock {part}"
        return f"{h12}:{minute:02d} {part}"


def _in_window(minute: int, start: str, end: str) -> bool:
    m = minute % 1440
    s, e = Clock.minutes(start), Clock.minutes(end)
    return s <= m < e if s <= e else (m >= s or m < e)


def moment(clock: Clock, turns: int) -> Moment:
    minute = Clock.minutes(clock.start) + turns * clock.minutes_per_turn
    period = clock.tide_period
    phase = (minute - Clock.minutes(clock.low_tide_at)) % period  # 0 = dead low
    half = period // 2
    to_low = (period - phase) % period
    to_high = (half - phase) % period
    if phase <= clock.low_window or phase >= period - clock.low_window:
        tide = "low"
    elif abs(phase - half) < clock.high_window:
        tide = "high"
    elif phase < half:
        tide = "rising"
    else:
        tide = "falling"
    night = _in_window(minute, *clock.night)
    fog = any(_in_window(minute, s, e) for s, e in clock.fog)
    return Moment(minute, tide, to_low, to_high, night, fog)


def describe(m: Moment) -> str:
    tide = {
        "low": "The tide is out, and the rocks to the north lie bare.",
        "high": "The tide is high.",
        "rising": "The tide is coming in.",
        "falling": "The tide is going out.",
    }[m.tide]
    if m.tide != "low":
        hours = m.minutes_to_low / 60
        when = "within the hour" if hours < 1 else f"in about {round(hours)} hour{'s' if round(hours) != 1 else ''}"
        tide += f" Low water {when}."
    sky = "It is dark out." if m.night else "There is still some daylight."
    fog = " Fog lies thick over everything." if m.fog else ""
    return f"By your pocket watch it is {m.spoken_time()}. {sky}{fog} {tide}"
