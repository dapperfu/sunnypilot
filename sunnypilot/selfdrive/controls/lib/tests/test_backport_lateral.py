"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import pytest

from cereal import car, custom, log, messaging
from opendbc.car.car_helpers import interfaces
from opendbc.car.subaru.values import CAR as SUBARU
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL, DT_MDL
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.locationd.torqued import TorqueEstimator, MIN_BUCKET_POINTS
from openpilot.sunnypilot.backport import toggles
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.blinker_pause_lateral import BlinkerPauseLateral
from openpilot.sunnypilot.selfdrive.controls.lib.relc import RoadEdgeLaneChangeController
from openpilot.sunnypilot.selfdrive.controls.lib.tests.test_latcontrol_torque_subaru_preglobal import make_controller, run
from openpilot.sunnypilot.selfdrive.selfdrived.events import EVENTS_SP

LaneChangeState = log.LaneChangeState


@pytest.fixture(autouse=True)
def toggles_dir(tmp_path, monkeypatch):
  monkeypatch.setattr(toggles, "TOGGLES_DIR", str(tmp_path))
  return tmp_path


def make_model(left_std=1., right_std=1., lane_probs=(1., 1., 1., 1.), left_y=-2., right_y=2., filled=True):
  model = messaging.new_message('modelV2').modelV2
  if filled:
    model.roadEdgeStds = [left_std, right_std]
    model.laneLineProbs = list(lane_probs)
    edges = model.init('roadEdges', 2)
    edges[0].y = [left_y]
    edges[1].y = [right_y]
  return model


class TestRoadEdgeLaneChange:
  def run(self, relc, seconds, v_ego=25., **kwargs):
    sp = custom.ModelDataV2SP.new_message()
    for _ in range(int(seconds / DT_MDL)):
      ret = relc.update_and_fill(make_model(**kwargs), sp, v_ego)
    return ret, sp

  def test_off_by_default(self):
    relc = RoadEdgeLaneChangeController()
    assert self.run(relc, 3., right_std=0.1, lane_probs=(1., 1., 1., 0.))[0] == (False, False)

  def test_right_edge(self, toggles_dir):
    (toggles_dir / "RoadEdgeLaneChangeEnabled").write_text("1")
    relc = RoadEdgeLaneChangeController()
    # confident road edge on the right and no lane line there
    (left, right), sp = self.run(relc, 3., right_std=0.1, lane_probs=(1., 1., 1., 0.))
    assert (left, right) == (False, True)
    assert sp.rightLaneChangeEdgeBlock and not sp.leftLaneChangeEdgeBlock
    # a lane line appears, so there is a lane to change into
    assert self.run(relc, 1., right_std=0.1)[0] == (False, False)

  def test_low_speed_and_unfilled_model(self, toggles_dir):
    (toggles_dir / "RoadEdgeLaneChangeEnabled").write_text("1")
    relc = RoadEdgeLaneChangeController()
    assert self.run(relc, 3., v_ego=5., right_std=0.1, lane_probs=(1., 1., 1., 0.))[0] == (False, False)
    assert self.run(relc, 3., filled=False)[0] == (False, False)


class TestDesireHelperRoadEdge:
  def setup_method(self):
    Params().put("AutoLaneChangeTimer", AutoLaneChangeMode.NUDGELESS)
    self.DH = DesireHelper()
    self.DH.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGELESS

  def run(self, seconds, right_edge, nudge=False, blindspot=False):
    CS = car.CarState.new_message(vEgo=25., rightBlinker=True, steeringPressed=nudge, steeringTorque=-100. if nudge else 0.,
                                  rightBlindspot=blindspot)
    for _ in range(int(seconds / DT_MDL)):
      self.DH.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGELESS
      self.DH.alc.param_read_counter = 1  # keep the mode set above
      self.DH.update(CS, True, 1.0, False, right_edge)
    return self.DH.lane_change_state

  def test_auto_lane_change_without_edge(self):
    assert self.run(1., right_edge=False) == LaneChangeState.laneChangeStarting

  def test_edge_blocks_auto_lane_change(self):
    assert self.run(3., right_edge=True) == LaneChangeState.preLaneChange
    # edge on the other side doesn't matter
    self.DH = DesireHelper()
    CS = car.CarState.new_message(vEgo=25., rightBlinker=True)
    for _ in range(40):
      self.DH.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGELESS
      self.DH.alc.param_read_counter = 1
      self.DH.update(CS, True, 1.0, True, False)
    assert self.DH.lane_change_state == LaneChangeState.laneChangeStarting

  def test_nudge_overrides_edge(self):
    assert self.run(3., right_edge=True) == LaneChangeState.preLaneChange
    assert self.run(0.1, right_edge=True, nudge=True) == LaneChangeState.laneChangeStarting

  def test_blindspot_still_blocks_nudge(self):
    assert self.run(1., right_edge=False, nudge=True, blindspot=True) == LaneChangeState.preLaneChange

  def test_event_defined(self):
    assert custom.OnroadEventSP.EventName.laneChangeRoadEdge in EVENTS_SP


class TestJerkAwareTorque:
  def test_off_by_default(self):
    controller, _ = make_controller(SUBARU.SUBARU_OUTBACK_PREGLOBAL)
    assert not controller.extension._jerk_aware_enabled

  def test_enabled(self, toggles_dir):
    (toggles_dir / "LateralJerkTorqueController").write_text("1")
    base, VM = make_controller(SUBARU.SUBARU_OUTBACK_PREGLOBAL)
    base.extension._jerk_aware_enabled = False
    controller, _ = make_controller(SUBARU.SUBARU_OUTBACK_PREGLOBAL)
    assert controller.extension._jerk_aware_enabled

    for sign in (1, -1):
      torque, _, lac_log = run(controller, VM, 25., sign * 0.002, frames=100)
      base_torque, _, _ = run(base, VM, 25., sign * 0.002, frames=100)
      assert lac_log.active
      assert abs(torque) <= 1.0
      assert (torque > 0) == (base_torque > 0)

    torque, _, _ = run(make_controller(SUBARU.SUBARU_OUTBACK_PREGLOBAL)[0], VM, 25., 0., frames=100)
    assert abs(torque) < 1e-6

  def test_nnlc_takes_precedence(self, toggles_dir):
    (toggles_dir / "LateralJerkTorqueController").write_text("1")
    controller, _ = make_controller(SUBARU.SUBARU_LEGACY_PREGLOBAL, nnlc=True)
    assert controller.extension._nnlc_enabled
    assert not controller.extension._jerk_aware_enabled


class TestLiveTorqueToggle:
  def estimator(self):
    CP = interfaces[SUBARU.SUBARU_OUTBACK_PREGLOBAL].get_non_essential_params(SUBARU.SUBARU_OUTBACK_PREGLOBAL)
    return TorqueEstimator(CP)

  def test_off_by_default(self):
    est = self.estimator()
    assert not est.use_params
    assert list(est.min_bucket_points) == list(MIN_BUCKET_POINTS)

  def test_enabled(self, toggles_dir):
    (toggles_dir / "LiveTorqueParamsToggle").write_text("1")
    est = self.estimator()
    assert est.use_params
    assert list(est.min_bucket_points) == list(MIN_BUCKET_POINTS)
    assert est.get_msg().liveTorqueParameters.useParams

  def test_relaxed(self, toggles_dir):
    (toggles_dir / "LiveTorqueParamsToggle").write_text("1")
    (toggles_dir / "LiveTorqueParamsRelaxedToggle").write_text("1")
    est = self.estimator()
    assert est.min_bucket_points[0] == 1
    assert est.min_lataccel_factor == 0.0
    assert est.max_friction == pytest.approx(2 * est.offline_friction)


class TestBlinkerReengageDelay:
  def make(self):
    bpl = BlinkerPauseLateral()
    bpl.get_params()
    bpl.enabled, bpl.is_metric, bpl.min_speed = True, False, 20
    return bpl

  def test_no_delay_by_default(self):
    bpl = self.make()
    assert bpl.update(car.CarState.new_message(vEgo=5., leftBlinker=True))
    assert not bpl.update(car.CarState.new_message(vEgo=5.))

  def test_delay(self, toggles_dir):
    (toggles_dir / "BlinkerLateralReengageDelay").write_text("2")
    bpl = self.make()
    assert bpl.update(car.CarState.new_message(vEgo=5., leftBlinker=True))
    off = car.CarState.new_message(vEgo=5.)
    assert all(bpl.update(off) for _ in range(int(1.9 / DT_CTRL)))
    for _ in range(int(0.2 / DT_CTRL)):
      bpl.update(off)
    assert not bpl.update(off)
