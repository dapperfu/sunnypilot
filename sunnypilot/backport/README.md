# Backports from newer sunnypilot

This branch is a prebuilt comma three (tici) build: the settings UI, the params library and the panda
firmware are compiled binaries. Features backported here are therefore Python only, and cannot add
settings toggles or new `Params` keys.

## Toggles

Backported features that are toggles upstream are controlled by files in `/data/backport_toggles/`,
one file per toggle containing `1` or `0`. A missing file means the default. Changes are picked up
within a few seconds, no reboot needed.

| Toggle            | Default | What it does                                                                 |
|-------------------|---------|------------------------------------------------------------------------------|
| `GreenLightAlert` | on      | Chime and "Green Light" alert when stopped with no lead and the light turns green |
| `LeadDepartAlert` | off     | Chime and "Lead Vehicle Departed" alert when stopped and the lead drives off |

```bash
mkdir -p /data/backport_toggles
echo -n 1 > /data/backport_toggles/LeadDepartAlert
```

Both alerts only fire while stopped with openpilot not engaged, and not before the car has moved once
after start.
