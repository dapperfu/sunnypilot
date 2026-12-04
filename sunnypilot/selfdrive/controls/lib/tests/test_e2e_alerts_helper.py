"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import pytest

from cereal import car, custom, log
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.sunnypilot.backport import toggles
from openpilot.sunnypilot.selfdrive.controls.lib.e2e_alerts_helper import E2EAlertsHelper
from openpilot.sunnypilot.selfdrive.selfdrived.events import EventsSP, EVENTS_SP, e2e_chime_alert
from openpilot.sunnypilot.selfdrive.selfdrived.events_base import ET

e2eChime = custom.OnroadEventSP.EventName.e2eChime


@pytest.fixture
def toggles_dir(tmp_path, monkeypatch):
  monkeypatch.setattr(toggles, "TOGGLES_DIR", str(tmp_path))
  return tmp_path


def make_sm(model_end_x=0., standstill=True, v_ego=0., gas=False, enabled=False, lead=False, d_rel=0.):
  CS = car.CarState.new_message(standstill=standstill, vEgo=v_ego, gasPressed=gas)
  CC = car.CarControl.new_message(enabled=enabled)
  model = log.ModelDataV2.new_message()
  model.position.x = [model_end_x * t / ModelConstants.T_IDXS[-1] for t in ModelConstants.T_IDXS]
  radar = log.RadarState.new_message()
  radar.leadOne.status = lead
  radar.leadOne.dRel = d_rel
  return {'carState': CS, 'carControl': CC, 'modelV2': model, 'radarState': radar}


def step(helper, seconds, **kwargs):
  chimes = 0
  green = lead_depart = False
  events = EventsSP()
  for _ in range(int(seconds / DT_MDL)):
    events.clear()
    helper.update(make_sm(**kwargs), events)
    chimes += events.has(e2eChime)
    green |= helper.green_light_alert
    lead_depart |= helper.lead_depart_alert
  return chimes, green, lead_depart


class TestToggles:
  def test_defaults(self, toggles_dir):
    assert toggles.get_bool("GreenLightAlert")
    assert not toggles.get_bool("LeadDepartAlert")

  def test_override(self, toggles_dir):
    (toggles_dir / "GreenLightAlert").write_text("0\n")
    (toggles_dir / "LeadDepartAlert").write_text("1")
    assert not toggles.get_bool("GreenLightAlert")
    assert toggles.get_bool("LeadDepartAlert")

  def test_garbage_falls_back_to_default(self, toggles_dir):
    (toggles_dir / "GreenLightAlert").write_text("maybe")
    assert toggles.get_bool("GreenLightAlert")


class TestE2EAlertsHelper:
  def test_green_light_chimes_once(self, toggles_dir):
    helper = E2EAlertsHelper()
    assert step(helper, 3., v_ego=10., standstill=False)[0] == 0   # driving
    assert step(helper, 5., model_end_x=2.)[0] == 0                # stopped at a red light, model plans to stay
    chimes, green, lead_depart = step(helper, 2., model_end_x=60.)  # model wants to go
    assert chimes == 1
    assert green and not lead_depart
    assert step(helper, 5., model_end_x=60.)[0] == 0               # no repeat until we have moved again

  def test_no_green_light_when_engaged_or_lead(self, toggles_dir):
    helper = E2EAlertsHelper()
    step(helper, 5., model_end_x=2., enabled=True)
    assert step(helper, 2., model_end_x=60., enabled=True)[0] == 0

    helper = E2EAlertsHelper()
    step(helper, 5., model_end_x=2., lead=True, d_rel=5.)
    assert step(helper, 2., model_end_x=60., lead=True, d_rel=5.)[0] == 0

  def test_green_light_disabled(self, toggles_dir):
    (toggles_dir / "GreenLightAlert").write_text("0")
    helper = E2EAlertsHelper()
    step(helper, 5., model_end_x=2.)
    assert step(helper, 2., model_end_x=60.)[0] == 0

  def test_lead_depart(self, toggles_dir):
    (toggles_dir / "LeadDepartAlert").write_text("1")
    helper = E2EAlertsHelper()
    step(helper, 3., v_ego=10., standstill=False, lead=True, d_rel=20.)
    assert step(helper, 5., lead=True, d_rel=4.)[0] == 0
    chimes, green, lead_depart = step(helper, 2., lead=True, d_rel=6.5)
    assert chimes == 1
    assert lead_depart and not green

  def test_lead_depart_off_by_default(self, toggles_dir):
    helper = E2EAlertsHelper()
    step(helper, 5., lead=True, d_rel=4.)
    assert step(helper, 2., lead=True, d_rel=6.5)[0] == 0


class TestE2EChimeAlert:
  @pytest.mark.parametrize("lead_depart, text", [(False, "Green Light"), (True, "Lead Vehicle Departed")])
  def test_alert_text(self, lead_depart, text):
    plan = custom.LongitudinalPlanSP.new_message()
    plan.e2eAlerts.greenLightAlert = not lead_depart
    plan.e2eAlerts.leadDepartAlert = lead_depart
    alert = EVENTS_SP[e2eChime][ET.PERMANENT](None, None, {'longitudinalPlanSP': plan}, False, 0, None)
    assert EVENTS_SP[e2eChime][ET.PERMANENT] is e2e_chime_alert
    assert alert.alert_text_1 == text
