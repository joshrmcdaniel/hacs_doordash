# DoorDash Bridge

Runs the DoorDash MQTT bridge on Home Assistant OS. Install the DoorDash custom
integration through HACS separately to create native entities and voice tools.

The app pulls `ghcr.io/joshrmcdaniel/doordash-bridge:master` and installs the pinned
official DoorDash CLI in its persistent data directory on first start. MQTT
connection details come from Supervisor's MQTT service.

See [DOCS.md](DOCS.md) for authentication and setup.
