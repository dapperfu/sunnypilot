"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

from cereal import custom, car
from openpilot.common.constants import CV
from openpilot.sunnypilot.backport import toggles
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Mode as SpeedLimitMode


def compare_cluster_target(v_cruise_cluster: float, target_set_speed: float, is_metric: bool) -> tuple[bool, bool]:
  speed_conv = CV.MS_TO_KPH if is_metric else CV.MS_TO_MPH
  v_cruise_cluster_conv = round(v_cruise_cluster * speed_conv)
  target_set_speed_conv = round(target_set_speed * speed_conv)

  req_plus = v_cruise_cluster_conv < target_set_speed_conv
  req_minus = v_cruise_cluster_conv > target_set_speed_conv

  return req_plus, req_minus


def speed_limit_assist_available(CP: car.CarParams, CP_SP: custom.CarParamsSP) -> bool:
  # same as upstream: never on Rivian, and it needs something that can change the car's speed
  if CP.brand == "rivian":
    return False

  if not CP.openpilotLongitudinalControl and CP_SP.pcmCruiseSpeed:
    return False

  return True


def get_speed_limit_mode(CP: car.CarParams, CP_SP: custom.CarParamsSP) -> SpeedLimitMode:
  # upstream rewrites the SpeedLimitMode param to warning when assist isn't available. the setting is a
  # file the user owns on this branch, so fall back without touching it.
  mode = SpeedLimitMode(toggles.get_int("SpeedLimitMode"))
  if mode == SpeedLimitMode.assist and not speed_limit_assist_available(CP, CP_SP):
    return SpeedLimitMode.warning

  return mode
