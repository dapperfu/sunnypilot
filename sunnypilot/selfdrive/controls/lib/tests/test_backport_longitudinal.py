"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time

import numpy as np
import pytest

from cereal import car, custom, log
from opendbc.car import structs
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.car.cruise import V_CRUISE_UNSET
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.sunnypilot.backport import toggles
from openpilot.sunnypilot.selfdrive.car.cruise_ext import VCruiseHelperSP
from openpilot.sunnypilot.selfdrive.controls.lib import longitudinal_planner
from openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlannerSP
from openpilot.sunnypilot.selfdrive.controls.lib.smart_cruise_control import map_controller
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Mode
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.helpers import get_speed_limit_mode
from openpilot.sunnypilot.selfdrive.selfdrived.events import EVENTS_SP, EventsSP, speed_limit_pre_active_alert
from openpilot.sunnypilot.selfdrive.selfdrived.events_base import ET

ButtonType = car.CarState.ButtonEvent.Type
EventNameSP = custom.OnroadEventSP.EventName
Source = custom.LongitudinalPlanSP.LongitudinalPlanSource
AssistState = custom.LongitudinalPlanSP.SpeedLimit.AssistState
VisionState = custom.LongitudinalPlanSP.SmartCruiseControl.VisionState

V_CRUISE = 30.  # m/s


class FakeMpc:
  mode = 'acc'
  crash_cnt = 0


class FakePubMaster:
  def __init__(self):
    self.sent = {}

  def send(self, service, msg):
    self.sent[service] = msg


class FakeSubMaster(dict):
  def all_checks(self, service_list=None):
    return True


@pytest.fixture(autouse=True)
def backport_env(tmp_path, monkeypatch):
  monkeypatch.setattr(toggles, "TOGGLES_DIR", str(tmp_path / "toggles"))
  monkeypatch.setattr(map_controller, "MEM_PARAMS_PATH", str(tmp_path / "mem"))
  monkeypatch.setattr(longitudinal_planner, "get_active_bundle", lambda: None)


def make_sm(v_ego=25., v_cruise=V_CRUISE, enabled=True, curve_lat_accel=0., map_limit=0.):
  model = log.ModelDataV2.new_message()
  n = len(ModelConstants.T_IDXS)
  model.velocity.x = [v_ego] * n
  model.orientationRate.z = [curve_lat_accel / max(v_ego, 0.1)] * n

  live_map = custom.LiveMapDataSP.new_message(speedLimitValid=map_limit > 0., speedLimit=map_limit)
  gps = log.GpsLocationData.new_message(unixTimestampMillis=int(time.time() * 1e3))

  return FakeSubMaster({
    'carState': car.CarState.new_message(vEgo=v_ego, vCruise=v_cruise * CV.MS_TO_KPH, vCruiseCluster=v_cruise * CV.MS_TO_KPH),
    'carControl': car.CarControl.new_message(enabled=enabled),
    'controlsState': log.ControlsState.new_message(),
    'selfdriveState': log.SelfdriveState.new_message(),
    'radarState': log.RadarState.new_message(),
    'modelV2': model,
    'liveMapDataSP': live_map,
    'carStateSP': custom.CarStateSP.new_message(),
    'gpsLocation': gps,
    'gpsLocationExternal': gps,
  })


def make_planner(op_long=True, pcm_cruise=True, pcm_cruise_speed=True):
  CP = structs.CarParams(openpilotLongitudinalControl=op_long, pcmCruise=pcm_cruise, brand="toyota")
  CP_SP = structs.CarParamsSP(pcmCruiseSpeed=pcm_cruise_speed)
  return LongitudinalPlannerSP(CP, CP_SP, FakeMpc())


def run(planner, seconds, v_cruise=V_CRUISE, **kwargs):
  sm = make_sm(v_cruise=v_cruise, **kwargs)
  out = (v_cruise, 0.)
  for _ in range(int(seconds / DT_MDL)):
    planner.update(sm)
    out = planner.update_targets(sm, sm['carState'].vEgo, 0., v_cruise)
  return out, sm


class TestDefaults:
  def test_everything_off_keeps_cruise_speed(self):
    planner = make_planner()
    (v_target, _), _ = run(planner, 5., curve_lat_accel=3., map_limit=15.)
    assert v_target == V_CRUISE
    assert planner.source == Source.cruise
    assert not planner.scc.vision.is_enabled
    assert not planner.scc.map.is_enabled
    assert not planner.sla.is_enabled
    # the map limit is still resolved for display and logging
    assert planner.resolver.speed_limit == pytest.approx(15.)


class TestSmartCruiseControlVision:
  def test_slows_for_predicted_curve(self):
    toggles.put("SmartCruiseControlVision", True)
    planner = make_planner()
    (v_target, a_target), _ = run(planner, 2., curve_lat_accel=3.)
    assert planner.scc.vision.state == VisionState.entering
    assert planner.source == Source.sccVision
    assert v_target < V_CRUISE
    assert a_target < 0.

  def test_straight_road_keeps_cruise_speed(self):
    toggles.put("SmartCruiseControlVision", True)
    planner = make_planner()
    (v_target, _), _ = run(planner, 2., curve_lat_accel=0.2)
    assert planner.scc.vision.state == VisionState.enabled
    assert v_target == V_CRUISE

  def test_inactive_when_car_drives_its_own_cruise(self):
    # stock ACC and no button control: openpilot can't slow the car, so don't pretend to
    toggles.put("SmartCruiseControlVision", True)
    planner = make_planner(op_long=False)
    (v_target, _), _ = run(planner, 2., curve_lat_accel=3.)
    assert planner.scc.vision.state == VisionState.disabled
    assert v_target == V_CRUISE

  def test_active_with_button_management(self):
    # stock ACC, but the set speed is driven by button presses towards vTarget
    toggles.put("SmartCruiseControlVision", True)
    planner = make_planner(op_long=False, pcm_cruise_speed=False)
    (v_target, _), sm = run(planner, 2., curve_lat_accel=3.)
    assert planner.scc.vision.state == VisionState.entering
    assert v_target < V_CRUISE

    pm = FakePubMaster()
    planner.publish_longitudinal_plan_sp(sm, pm)
    assert pm.sent['longitudinalPlanSP'].longitudinalPlanSP.vTarget == pytest.approx(v_target)


class TestSmartCruiseControlMap:
  def test_reads_target_velocities_written_by_mapd(self, tmp_path):
    (tmp_path / "mem" / "d").mkdir(parents=True)
    (tmp_path / "mem" / "d" / "MapTargetVelocities").write_text('[{"latitude": 1.0, "longitude": 2.0, "velocity": 12.5}]')
    assert map_controller.velocities_from_param("MapTargetVelocities") == [{"latitude": 1.0, "longitude": 2.0, "velocity": 12.5}]

  @pytest.mark.parametrize("content", [None, "", "{}", "not json"])
  def test_missing_or_bad_file(self, tmp_path, content):
    if content is not None:
      (tmp_path / "mem" / "d").mkdir(parents=True)
      (tmp_path / "mem" / "d" / "MapTargetVelocities").write_text(content)
    assert map_controller.velocities_from_param("MapTargetVelocities") is None

    toggles.put("SmartCruiseControlMap", True)
    planner = make_planner()
    (v_target, _), _ = run(planner, 1.)
    assert v_target == V_CRUISE


class TestSpeedLimitAssist:
  def test_mode_falls_back_to_warning_without_speed_control(self):
    toggles.put("SpeedLimitMode", int(Mode.assist))
    CP_SP = structs.CarParamsSP(pcmCruiseSpeed=True)
    assert get_speed_limit_mode(structs.CarParams(openpilotLongitudinalControl=True, brand="toyota"), CP_SP) == Mode.assist
    assert get_speed_limit_mode(structs.CarParams(openpilotLongitudinalControl=False, brand="subaru"), CP_SP) == Mode.warning
    assert get_speed_limit_mode(structs.CarParams(openpilotLongitudinalControl=True, brand="rivian"), CP_SP) == Mode.warning

  def test_pcm_long_follows_limit_once_set_speed_is_maxed(self):
    toggles.put("SpeedLimitMode", int(Mode.assist))
    planner = make_planner()
    limit = 25 * CV.MPH_TO_MS

    # set speed below the confirm value: assist asks for it, and doesn't touch the target
    (v_target, _), _ = run(planner, 2., v_ego=limit, map_limit=limit)
    assert planner.sla.state == AssistState.preActive
    assert EventNameSP.speedLimitPreActive in planner.events_sp.names
    assert v_target == pytest.approx(limit)  # pcm long caps to the limit while it waits

    # driver raises the set speed to 70 mph to confirm
    v_cruise = 70 * CV.MPH_TO_MS
    (v_target, _), _ = run(planner, 1., v_cruise=v_cruise, v_ego=limit, map_limit=limit)
    assert planner.sla.state == AssistState.active
    assert planner.source == Source.speedLimitAssist
    assert v_target == pytest.approx(limit)

  def test_offset(self):
    toggles.put("SpeedLimitOffsetType", 1)
    toggles.put("SpeedLimitValueOffset", 5)
    planner = make_planner()
    limit = 25 * CV.MPH_TO_MS
    run(planner, 1., v_ego=limit, map_limit=limit)
    assert planner.resolver.speed_limit_final == pytest.approx(30 * CV.MPH_TO_MS)


class TestPublish:
  def test_message(self):
    toggles.put("SmartCruiseControlVision", True)
    planner = make_planner()
    _, sm = run(planner, 2., curve_lat_accel=3., map_limit=20.)
    pm = FakePubMaster()
    planner.publish_longitudinal_plan_sp(sm, pm)

    plan = pm.sent['longitudinalPlanSP'].longitudinalPlanSP
    assert plan.longitudinalPlanSource == Source.sccVision
    assert plan.vTarget < V_CRUISE
    assert plan.smartCruiseControl.vision.active
    assert plan.smartCruiseControl.vision.maxPredictedLateralAccel == pytest.approx(3., abs=1e-3)
    assert plan.speedLimit.resolver.speedLimit == pytest.approx(20.)
    assert plan.speedLimit.resolver.source == custom.LongitudinalPlanSP.SpeedLimit.Source.map
    assert plan.speedLimit.assist.state == AssistState.disabled


class TestEvents:
  @pytest.mark.parametrize("name", ["speedLimitActive", "speedLimitChanged", "speedLimitPreActive", "speedLimitPending"])
  def test_defined(self, name):
    assert ET.WARNING in EVENTS_SP[getattr(EventNameSP, name)]
    events = EventsSP()
    events.add(getattr(EventNameSP, name))
    assert len(events.to_msg()) == 1

  @pytest.mark.parametrize("pcm_cruise, v_cruise_mph, expected", [
    (True, 40, "Speed Limit Assist: set to 70 mph to engage"),
    (False, 40, "Press - to confirm 25 mph speed limit"),
    (False, 20, "Press + to confirm 25 mph speed limit"),
  ])
  def test_pre_active_text(self, pcm_cruise, v_cruise_mph, expected):
    CP = car.CarParams.new_message(openpilotLongitudinalControl=True, pcmCruise=pcm_cruise)
    CS = car.CarState.new_message(vCruiseCluster=v_cruise_mph * CV.MPH_TO_KPH)
    plan = custom.LongitudinalPlanSP.new_message()
    plan.speedLimit.resolver.speedLimitFinalLast = 25 * CV.MPH_TO_MS
    alert = speed_limit_pre_active_alert(CP, CS, {'longitudinalPlanSP': plan}, False, 0, None)
    assert alert.alert_text_1 == expected


class TestCruiseHelperNonPcm:
  def make_plan(self, state, limit):
    plan = custom.LongitudinalPlanSP.new_message()
    plan.speedLimit.assist.state = state
    plan.speedLimit.resolver.speedLimitFinalLast = limit
    plan.speedLimit.resolver.speedLimitLastValid = limit > 0.
    return plan

  def test_set_speed_snaps_to_limit_when_assist_activates(self):
    helper = VCruiseHelperSP(structs.CarParams(), structs.CarParamsSP(pcmCruiseSpeed=True))
    helper.v_cruise_kph = helper.v_cruise_cluster_kph = 100.
    limit = 60 * CV.KPH_TO_MS

    helper.update_speed_limit_assist(True, self.make_plan(AssistState.preActive, limit))
    helper.update_speed_limit_assist_v_cruise_non_pcm()
    assert helper.v_cruise_kph == 100.
    # while it asks, the confirming button press must not also change the set speed
    assert helper.update_speed_limit_assist_pre_active_confirmed(ButtonType.decelCruise)
    assert not helper.update_speed_limit_assist_pre_active_confirmed(ButtonType.accelCruise)

    helper.update_speed_limit_assist(True, self.make_plan(AssistState.active, limit))
    helper.update_speed_limit_assist_v_cruise_non_pcm()
    assert helper.v_cruise_kph == pytest.approx(60.)

  def test_untouched_while_assist_is_off(self):
    helper = VCruiseHelperSP(structs.CarParams(), structs.CarParamsSP(pcmCruiseSpeed=True))
    helper.v_cruise_kph = helper.v_cruise_cluster_kph = 100.
    helper.update_speed_limit_assist(True, self.make_plan(AssistState.disabled, 0.))
    helper.update_speed_limit_assist_v_cruise_non_pcm()
    assert helper.v_cruise_kph == 100.
    assert not helper.update_speed_limit_assist_pre_active_confirmed(ButtonType.decelCruise)


class TestToggleSettings:
  def test_int_ranges(self):
    assert toggles.get_int("SpeedLimitMode") == 1
    assert toggles.get_int("SpeedLimitPolicy") == 3
    toggles.put("SpeedLimitValueOffset", -5)
    assert toggles.get_int("SpeedLimitValueOffset") == -5
    toggles.put("SpeedLimitPolicy", 9)  # out of range, back to default
    assert toggles.get_int("SpeedLimitPolicy") == 3

  def test_unknown_key(self):
    with pytest.raises(KeyError):
      toggles.put("NotASetting", 1)


def test_unset_targets_never_win():
  # targets that aren't active report V_CRUISE_UNSET, which must sort above any real cruise speed
  assert V_CRUISE_UNSET > 145 * CV.KPH_TO_MS
  assert np.isfinite(V_CRUISE_UNSET)
