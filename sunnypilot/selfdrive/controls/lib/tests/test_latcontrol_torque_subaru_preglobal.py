"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import numpy as np
import pytest

from cereal import car, log
from opendbc.car.car_helpers import interfaces
from opendbc.car.subaru.values import CAR as SUBARU
from opendbc.car.vehicle_model import VehicleModel
from openpilot.common.mock.generators import generate_livePose
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.car.helpers import convert_to_capnp
from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
from openpilot.selfdrive.locationd.helpers import Pose
from openpilot.sunnypilot.selfdrive.car import interfaces as sunnypilot_interfaces
from openpilot.sunnypilot.selfdrive.controls.lib.nnlc.tests.test_nnlc import generate_modelV2

PREGLOBAL = [SUBARU.SUBARU_FORESTER_PREGLOBAL, SUBARU.SUBARU_LEGACY_PREGLOBAL,
             SUBARU.SUBARU_OUTBACK_PREGLOBAL, SUBARU.SUBARU_OUTBACK_PREGLOBAL_2018]

LAT_DELAY = 0.2


def make_controller(car_name, nnlc=False):
  params = Params()
  params.put_bool("NeuralNetworkLateralControl", nnlc)

  CarInterface = interfaces[car_name]
  CP = CarInterface.get_non_essential_params(car_name)
  CP_SP = CarInterface.get_non_essential_params_sp(CP, car_name)
  CI = CarInterface(CP, CP_SP)
  sunnypilot_interfaces.setup_interfaces(CI, params)
  CP_SP = convert_to_capnp(CP_SP)

  controller = LatControlTorque(CP.as_reader(), CP_SP.as_reader(), CI)
  model_v2 = generate_modelV2().modelV2
  controller.extension.update_model_v2(model_v2)
  controller.extension.update_lateral_lag(LAT_DELAY)
  controller.extension.update_limits()
  return controller, VehicleModel(CP)


def run(controller, VM, v_ego, desired_curvature, steering_angle_deg=0.0, frames=1):
  CS = car.CarState.new_message()
  CS.vEgo = v_ego
  CS.steeringAngleDeg = steering_angle_deg
  lp = log.LiveParametersData.new_message()
  pose = Pose.from_live_pose(generate_livePose().livePose)
  for _ in range(frames):
    out = controller.update(True, CS, VM, lp, False, desired_curvature, pose, False, LAT_DELAY)
  return out


class TestLatControlTorqueSubaruPreglobal:
  @pytest.mark.parametrize("car_name", PREGLOBAL)
  def test_uses_torque_controller(self, car_name):
    CP = interfaces[car_name].get_non_essential_params(car_name)
    assert CP.lateralTuning.which() == 'torque'

  @pytest.mark.parametrize("car_name", PREGLOBAL)
  def test_straight_is_zero(self, car_name):
    controller, VM = make_controller(car_name)
    torque, _, lac_log = run(controller, VM, 25., 0., frames=200)
    assert lac_log.active
    assert lac_log.version == 0
    assert abs(torque) < 1e-6

  @pytest.mark.parametrize("car_name", PREGLOBAL)
  def test_direction(self, car_name):
    # torque output is negated lateral accel, same convention as before
    for sign in (1, -1):
      controller, VM = make_controller(car_name)
      torque, _, lac_log = run(controller, VM, 25., sign * 0.002, frames=200)
      assert np.sign(torque) == -sign
      assert np.sign(lac_log.desiredLateralAccel) == sign
      assert abs(torque) <= 1.0

  @pytest.mark.parametrize("car_name", PREGLOBAL)
  def test_error_setpoint_is_delayed(self, car_name):
    # the error term compares the measurement to what was requested lat_delay ago, the feedforward acts right away
    controller, VM = make_controller(car_name)
    run(controller, VM, 25., 0., frames=150)
    desired_lat_accel = 0.002 * 25. ** 2

    _, _, lac_log = run(controller, VM, 25., 0.002)
    assert lac_log.desiredLateralAccel == pytest.approx(desired_lat_accel, rel=1e-3)  # jerk term covers the step itself
    assert lac_log.f > 0

    _, _, lac_log = run(controller, VM, 25., 0.002, frames=int(LAT_DELAY / DT_CTRL) + 5)
    assert lac_log.desiredLateralAccel == pytest.approx(desired_lat_accel, rel=1e-3)
    assert lac_log.desiredLateralJerk == pytest.approx(0., abs=1e-3)

  @pytest.mark.parametrize("car_name", PREGLOBAL)
  def test_low_speed_output_bounded(self, car_name):
    controller, VM = make_controller(car_name)
    one_degree = -VM.calc_curvature(math.radians(1.0), 2.0, 0.0)
    torque, _, _ = run(controller, VM, 2.0, one_degree)
    assert abs(torque) <= 1.0

  def test_nnlc_keeps_own_pid(self):
    # the base PID has a large speed dependent kp at low speed that must not leak into NNLC's torque space PID
    controller, VM = make_controller(SUBARU.SUBARU_LEGACY_PREGLOBAL, nnlc=True)
    assert controller.extension._nnlc_enabled
    assert controller.extension._pid is not controller.pid

    one_degree = -VM.calc_curvature(math.radians(1.0), 2.0, 0.0)
    torque, _, _ = run(controller, VM, 2.0, one_degree)
    assert abs(torque) < 0.3
