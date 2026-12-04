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

One setting is a number instead of `1`/`0`:

| Setting | Default | What it does |
|---------|---------|--------------|
| `BlinkerLateralReengageDelay` | 0 | Seconds to keep steering paused after the blinker turns off, when Pause Lateral Control with Blinker is on |

```bash
mkdir -p /data/backport_toggles
echo -n 1 > /data/backport_toggles/LeadDepartAlert
```

The green light and lead departure alerts only fire while stopped with openpilot not engaged, and not before the car has moved once
after start.
