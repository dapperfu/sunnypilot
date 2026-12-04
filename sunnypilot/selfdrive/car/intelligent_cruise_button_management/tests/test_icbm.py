"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import pytest

from cereal import car, custom
from opendbc.car import structs
from opendbc.car.car_helpers import interfaces
from opendbc.car.chrysler.values import CAR as CHRYSLER
from opendbc.car.honda.values import CAR as HONDA
from opendbc.car.hyundai.values import CAR as HYUNDAI
from opendbc.car.mazda.values import CAR as MAZDA
from opendbc.car.subaru.values import CAR as SUBARU
from opendbc.car.toyota.values import CAR as TOYOTA
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.car.cruise import VCruiseHelper, V_CRUISE_UNSET
from openpilot.selfdrive.car.helpers import convert_carControlSP
from openpilot.sunnypilot.backport import toggles
from openpilot.sunnypilot.selfdrive.car import interfaces as sunnypilot_interfaces
from openpilot.sunnypilot.selfdrive.car.intelligent_cruise_button_management.controller import IntelligentCruiseButtonManagement, \
  INACTIVE_TIMER

ButtonEvent = car.CarState.ButtonEvent
ButtonType = car.CarState.ButtonEvent.Type
State = custom.IntelligentCruiseButtonManagement.IntelligentCruiseButtonManagementState
SendButtonState = custom.IntelligentCruiseButtonManagement.SendButtonState


@pytest.fixture(autouse=True)
def toggles_dir(tmp_path, monkeypatch):
  monkeypatch.setattr(toggles, "TOGGLES_DIR", str(tmp_path))


def make_interface(car_name, icbm=True):
  toggles.put("IntelligentCruiseButtonManagement", icbm)
  CarInterface = interfaces[car_name]
  CP = CarInterface.get_non_essential_params(car_name)
  CP_SP = CarInterface.get_non_essential_params_sp(CP, car_name)
  CI = CarInterface(CP, CP_SP)
  sunnypilot_interfaces.setup_interfaces(CI)
  return CI


def make_plan(v_target_mph):
  return custom.LongitudinalPlanSP.new_message(vTarget=v_target_mph * CV.MPH_TO_MS)


def make_cs(set_speed_mph, buttons=()):
  CS = car.CarState.new_message()
  CS.cruiseState.speedCluster = set_speed_mph * CV.MPH_TO_MS
  CS.buttonEvents = [ButtonEvent(type=t, pressed=p) for t, p in buttons]
  return CS


class TestAvailability:
  @pytest.mark.parametrize("car_name", [HONDA.HONDA_ACCORD, HONDA.HONDA_CIVIC_BOSCH, MAZDA.MAZDA_CX5_2022])
  def test_enabled_on_supported_cars(self, car_name):
    CI = make_interface(car_name)
    assert CI.CP_SP.intelligentCruiseButtonManagementAvailable
    assert not CI.CP_SP.pcmCruiseSpeed

  @pytest.mark.parametrize("car_name", [HONDA.HONDA_ACCORD, MAZDA.MAZDA_CX5_2022])
  def test_off_by_default(self, car_name):
    CI = make_interface(car_name, icbm=False)
    assert CI.CP_SP.intelligentCruiseButtonManagementAvailable
    assert CI.CP_SP.pcmCruiseSpeed

  # hyundai and chrysler have it upstream, but the panda firmware on this branch blocks the buttons it needs
  @pytest.mark.parametrize("car_name", [HONDA.HONDA_CIVIC, HYUNDAI.HYUNDAI_SONATA, CHRYSLER.CHRYSLER_PACIFICA_2018_HYBRID,
                                        SUBARU.SUBARU_OUTBACK_PREGLOBAL, TOYOTA.TOYOTA_RAV4_TSS2])
  def test_unsupported_cars_keep_stock_cruise(self, car_name):
    CI = make_interface(car_name)
    assert not CI.CP_SP.intelligentCruiseButtonManagementAvailable
    assert CI.CP_SP.pcmCruiseSpeed

  def test_not_with_openpilot_longitudinal(self):
    toggles.put("IntelligentCruiseButtonManagement", True)
    CarInterface = interfaces[HONDA.HONDA_ACCORD]
    CP = CarInterface.get_non_essential_params(HONDA.HONDA_ACCORD)
    CP.openpilotLongitudinalControl = True
    CI = CarInterface(CP, CarInterface.get_non_essential_params_sp(CP, HONDA.HONDA_ACCORD))
    sunnypilot_interfaces.setup_interfaces(CI)
    assert CI.CP_SP.pcmCruiseSpeed


class TestController:
  def setup_method(self):
    self.CP = structs.CarParams(pcmCruise=True)
    self.icbm = IntelligentCruiseButtonManagement(self.CP, structs.CarParamsSP(pcmCruiseSpeed=False))
    self.CC = car.CarControl.new_message(enabled=True)

  def run(self, seconds, set_speed_mph, v_target_mph, buttons=()):
    for _ in range(int(seconds / DT_CTRL)):
      self.icbm.run(make_cs(set_speed_mph, buttons), self.CC, make_plan(v_target_mph), False)
      buttons = ()
    return self.icbm.cruise_button

  def test_does_nothing_when_car_owns_set_speed(self):
    icbm = IntelligentCruiseButtonManagement(self.CP, structs.CarParamsSP(pcmCruiseSpeed=True))
    for _ in range(200):
      icbm.run(make_cs(70), self.CC, make_plan(50), False)
    assert icbm.state == State.inactive
    assert icbm.cruise_button == SendButtonState.none

  def test_waits_before_first_press(self):
    assert self.run(INACTIVE_TIMER / 2, 70, 50) == SendButtonState.none
    assert self.icbm.state == State.preActive

  def test_decreases_to_target_then_holds(self):
    assert self.run(1., 70, 50) == SendButtonState.decrease
    assert self.run(0.1, 51, 50) == SendButtonState.decrease
    assert self.run(0.1, 50, 50) == SendButtonState.none
    assert self.icbm.state == State.holding

  def test_increases_to_target_then_holds(self):
    assert self.run(1., 40, 50) == SendButtonState.increase
    assert self.run(0.1, 50, 50) == SendButtonState.none
    assert self.icbm.state == State.holding

  def test_never_below_minimum_set_speed(self):
    # 20 mph is the lowest the buttons are driven to, whatever the target
    assert self.run(1., 20, 10) == SendButtonState.none

  def test_stops_when_disengaged(self):
    assert self.run(1., 70, 50) == SendButtonState.decrease
    self.CC = car.CarControl.new_message(enabled=False)
    assert self.run(0.05, 70, 50) == SendButtonState.none
    assert self.icbm.state == State.inactive

  def test_stops_while_driver_holds_a_button(self):
    assert self.run(1., 70, 50) == SendButtonState.decrease
    assert self.run(0.5, 70, 50, buttons=[(ButtonType.accelCruise, True)]) == SendButtonState.none
    # and picks up again after release
    assert self.run(1., 70, 50, buttons=[(ButtonType.accelCruise, False)]) == SendButtonState.decrease

  def test_stops_while_driver_overrides_with_gas(self):
    assert self.run(1., 70, 50) == SendButtonState.decrease
    self.CC.cruiseControl.override = True
    assert self.run(0.05, 70, 50) == SendButtonState.none


class TestCruiseHelper:
  def make(self, pcm_cruise_speed):
    CP = structs.CarParams(pcmCruise=True)
    return VCruiseHelper(CP, structs.CarParamsSP(pcmCruiseSpeed=pcm_cruise_speed))

  def make_cs(self, speed_kph, buttons=()):
    CS = car.CarState.new_message()
    CS.cruiseState.available = True
    CS.cruiseState.speed = speed_kph * CV.KPH_TO_MS
    CS.cruiseState.speedCluster = speed_kph * CV.KPH_TO_MS
    CS.buttonEvents = [ButtonEvent(type=t, pressed=p) for t, p in buttons]
    return CS

  def test_stock_behavior_follows_car_set_speed(self):
    helper = self.make(True)
    helper.update_v_cruise(self.make_cs(100.), True, True)
    assert helper.v_cruise_kph == pytest.approx(100.)
    helper.update_v_cruise(self.make_cs(80.), True, True)
    assert helper.v_cruise_kph == pytest.approx(80.)

  def test_button_management_keeps_own_set_speed(self):
    helper = self.make(False)
    CS = self.make_cs(100.)
    # not engaged yet: still mirrors the car
    helper.update_v_cruise(CS, False, True)
    assert helper.v_cruise_kph == pytest.approx(100.)

    helper.initialize_v_cruise(CS, False, False)
    helper.update_v_cruise(CS, True, True)
    own_speed = helper.v_cruise_kph
    assert own_speed != V_CRUISE_UNSET

    # the car's set speed being driven down by button presses must not move openpilot's own set speed
    for speed in (95., 90., 85.):
      helper.update_v_cruise(self.make_cs(speed), True, True)
    assert helper.v_cruise_kph == own_speed

    # a driver press does
    helper.update_v_cruise(self.make_cs(85., [(ButtonType.accelCruise, True)]), True, True)
    helper.update_v_cruise(self.make_cs(85., [(ButtonType.accelCruise, False)]), True, True)
    assert helper.v_cruise_kph > own_speed


class TestCarControllers:
  def apply(self, CI, send_button, frames=100):
    CC = car.CarControl.new_message(enabled=True).as_reader()
    CC_SP = custom.CarControlSP.new_message()
    CC_SP.intelligentCruiseButtonManagement.sendButton = send_button
    CC_SP = convert_carControlSP(CC_SP.as_reader())
    CI.update([])  # car controllers read state the car state parser sets up
    sent = []
    for i in range(frames):
      _, can_sends = CI.apply(CC, CC_SP, int(i * DT_CTRL * 1e9))
      sent.extend(can_sends)
    return sent

  @pytest.mark.parametrize("car_name, addr", [(HONDA.HONDA_ACCORD, 0x296), (HONDA.HONDA_CIVIC_BOSCH, 0x296), (MAZDA.MAZDA_CX5_2022, 0x09d)])
  def test_buttons_sent_only_when_requested(self, car_name, addr):
    CI = make_interface(car_name)
    assert not [m for m in self.apply(CI, SendButtonState.none) if m[0] == addr]

    inc = [m[1] for m in self.apply(CI, SendButtonState.increase) if m[0] == addr]
    dec = [m[1] for m in self.apply(CI, SendButtonState.decrease) if m[0] == addr]
    assert inc and dec
    assert set(inc).isdisjoint(dec)

  @pytest.mark.parametrize("car_name, addr", [(HONDA.HONDA_ACCORD, 0x296), (MAZDA.MAZDA_CX5_2022, 0x09d)])
  def test_press_rate_is_limited(self, car_name, addr):
    CI = make_interface(car_name)
    presses = [m for m in self.apply(CI, SendButtonState.decrease, frames=100) if m[0] == addr]
    assert 0 < len(presses) <= 20  # one second of frames
