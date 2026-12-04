"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import os

# This branch ships a prebuilt params library and settings UI, so features backported from
# newer sunnypilot can't register new Params keys or get a toggle in the UI.
# Their toggles live here instead: one file per toggle, containing "1" or "0".
#   echo -n 0 > /data/backport_toggles/GreenLightAlert
# A missing or unreadable file means the default below.
TOGGLES_DIR = os.getenv("BACKPORT_TOGGLES_DIR", "/data/backport_toggles")

DEFAULTS: dict[str, bool] = {
  "GreenLightAlert": True,   # chime + alert when the light turns green while stopped without a lead
  "LeadDepartAlert": False,  # chime + alert when the lead drives off while stopped
  "RoadEdgeLaneChangeEnabled": False,  # block auto lane changes towards a road edge, a nudge still overrides
  "LateralJerkTorqueController": False,  # jerk-aware torque controller, ignored while NNLC is on. read at start of drive
  "LiveTorqueParamsToggle": False,  # self-tune lateral accel factor and friction on cars without it. read at start of drive
  "LiveTorqueParamsRelaxedToggle": False,  # let the self-tune settle with less data and wider limits. read at start of drive
  "SmartCruiseControlVision": False,  # slow down for curves the driving model sees. needs openpilot longitudinal
  "IntelligentCruiseButtonManagement": False,  # press the car's cruise buttons to follow openpilot's speed. read at start of drive
  "SmartCruiseControlMap": False,  # slow down for curves from map data. needs openpilot longitudinal and OSM maps
}

INT_DEFAULTS: dict[str, int] = {
  "BlinkerLateralReengageDelay": 0,  # seconds to keep lateral paused after the blinker turns off (Pause Lateral on Blinker)
  "SpeedLimitMode": 1,  # 0 off, 1 information, 2 warning, 3 assist (assist needs openpilot longitudinal)
  "SpeedLimitPolicy": 3,  # 0 car only, 1 map only, 2 car first, 3 map first, 4 lowest of both
  "SpeedLimitOffsetType": 0,  # 0 off, 1 fixed, 2 percentage
  "SpeedLimitValueOffset": 0,  # offset over the limit: mph or km/h when fixed, percent when percentage
}

# (min, max) for settings that aren't simply "0 or more"
INT_RANGES: dict[str, tuple[int, int]] = {
  "SpeedLimitMode": (0, 3),
  "SpeedLimitPolicy": (0, 4),
  "SpeedLimitOffsetType": (0, 2),
  "SpeedLimitValueOffset": (-30, 30),
}


def _read(key: str) -> str | None:
  try:
    with open(os.path.join(TOGGLES_DIR, key)) as f:
      return f.read().strip()
  except OSError:
    return None


def get_int(key: str) -> int:
  default = INT_DEFAULTS[key]
  try:
    value = int(_read(key))
  except (TypeError, ValueError):
    return default

  if key in INT_RANGES:
    low, high = INT_RANGES[key]
    return value if low <= value <= high else default
  return max(0, value)


def get_bool(key: str) -> bool:
  default = DEFAULTS[key]
  value = _read(key)

  if value == "1":
    return True
  if value == "0":
    return False
  return default


def put(key: str, value: bool | int) -> None:
  if key not in DEFAULTS and key not in INT_DEFAULTS:
    raise KeyError(key)

  os.makedirs(TOGGLES_DIR, exist_ok=True)
  with open(os.path.join(TOGGLES_DIR, key), "w") as f:
    f.write(str(int(value)))
