# Backports from newer sunnypilot

This branch is a prebuilt comma three (tici) build: the settings UI, the params library and the panda
firmware are compiled binaries. Features backported here are therefore Python only, and cannot add
settings toggles or new `Params` keys.

## Toggles

Backported features that are toggles upstream are controlled by files in `/data/backport_toggles/`,
one file per toggle containing `1` or `0`. A missing file means the default. Unless noted, changes are
picked up within a few seconds, no reboot needed.

| Toggle            | Default | What it does                                                                 |
|-------------------|---------|------------------------------------------------------------------------------|
| `GreenLightAlert` | on      | Chime and "Green Light" alert when stopped with no lead and the light turns green |
| `LeadDepartAlert` | off     | Chime and "Lead Vehicle Departed" alert when stopped and the lead drives off |
| `RoadEdgeLaneChangeEnabled` | off | Blocks automatic lane changes towards a road edge ("Lane Change Unavailable: Road Edge"). A steering nudge still overrides |
| `LateralJerkTorqueController` | off | Jerk-aware torque controller. Ignored while NNLC is on. Read at the start of a drive |
| `LiveTorqueParamsToggle` | off | Self-tunes lateral acceleration factor and friction on cars that don't have it stock (e.g. Subaru). Read at the start of a drive |
| `LiveTorqueParamsRelaxedToggle` | off | Lets the self-tune settle with less data and wider limits. Needs `LiveTorqueParamsToggle`. Read at the start of a drive |
| `IntelligentCruiseButtonManagement` | off | On cars that keep their own cruise control, presses the car's cruise + and - buttons so its set speed follows openpilot's target. Honda Bosch and Mazda only. Read at the start of a drive |
| `SmartCruiseControlVision` | off | Slows down for curves the driving model sees ahead. Needs openpilot longitudinal control or button management |
| `SmartCruiseControlMap` | off | Slows down for curves from OpenStreetMap data. Needs openpilot longitudinal control or button management, and downloaded OSM maps |

One setting is a number instead of `1`/`0`:

| Setting | Default | What it does |
|---------|---------|--------------|
| `BlinkerLateralReengageDelay` | 0 | Seconds to keep steering paused after the blinker turns off, when Pause Lateral Control with Blinker is on |
| `SpeedLimitMode` | 1 | `0` off, `1` information, `2` warning, `3` assist. Assist needs openpilot longitudinal control or button management and falls back to warning without them. Never assist on Rivian |
| `SpeedLimitPolicy` | 3 | Where the speed limit comes from: `0` car only, `1` map only, `2` car first, `3` map first, `4` lowest of both |
| `SpeedLimitOffsetType` | 0 | `0` none, `1` fixed, `2` percentage |
| `SpeedLimitValueOffset` | 0 | How far over the limit to drive, -30 to 30: mph or km/h when fixed, percent when percentage |

A value outside the listed range is ignored and the default is used.

```bash
mkdir -p /data/backport_toggles
echo -n 1 > /data/backport_toggles/LeadDepartAlert
```

The green light and lead departure alerts only fire while stopped with openpilot not engaged, and not before the car has moved once
after start.

## Speed Limit Assist

The settings UI and the speed limit sign on the driving screen are part of the compiled UI and were not
backported, so Speed Limit Assist talks through text alerts:

- Cars where the car's own cruise computer holds the set speed (most Toyota, Honda): the alert asks you to
  raise the set speed to 70 or 80 mph (120 or 130 km/h). Once it is there, openpilot follows the speed limit.
- Cars where openpilot holds the set speed (Hyundai, GM, Volkswagen with openpilot longitudinal): the alert asks
  you to press + or - once to accept a new limit. The set speed then follows the limit.

The speed limit comes from OpenStreetMap data. No car on this branch reports its own speed limit yet, so
policies `0` and `2` behave like "no limit" and "map" respectively.

Modes `1` and `2` only log the resolved limit in `longitudinalPlanSP`; there is no sign or warning to show it.

## Not backported

- Anything in the settings or driving screen UI.
- Intelligent Cruise Button Management for Hyundai, Kia, Genesis, Chrysler, Jeep and Ram. Upstream changed the
  panda firmware to let the "set speed down" (and for Chrysler, "up") button through, and this branch's firmware is
  the older prebuilt one, so only half the presses would reach the car.
- Without button management or openpilot longitudinal control, Smart Cruise Control and Speed Limit Assist do
  nothing. That is every Subaru, Nissan, Ford and stock-ACC Toyota: upstream has no button management for them either.
- Subaru stop and go: needs a panda firmware rebuild.

## Intelligent Cruise Button Management

With it on, openpilot keeps its own set speed, changed with the cruise buttons as on a car with openpilot
longitudinal control, and presses the car's buttons until the car's set speed matches the lowest of that,
Smart Cruise Control and Speed Limit Assist. It never drives the car's set speed below 20 mph (30 km/h), and stops
pressing while you hold a cruise button or the gas.
