# Home Assistant (192.168.1.254) host files

Nothing here is deployed by CI. The repo copy is the source of truth; install by hand over
`ssh homeassistant` (the Advanced SSH add-on, which has `SUPERVISOR_TOKEN`, `python3`, `curl` and `jq`).

| File | Lives at | What it is |
|---|---|---|
| `it_agent.yaml` | `/config/packages/it_agent.yaml` | Forwards IT-agent notification buttons (see `docs/it-agent.md`) |
| `kiosk_flip.yaml` | `/config/packages/kiosk_flip.yaml` | Kiosk view switch, Grafana alert webhook sensor, flip automations |
| `dashboard-homelab.json` | storage dashboard `dashboard-homelab` | The yoga-node kiosk page: 4-camera grid or Grafana panel |
| `lovelace_save.py` | run from anywhere on the add-on | Saves a storage dashboard through HA's WebSocket API |

## Kiosk: cameras by default, Grafana while an alert fires

The yoga-node kiosk opens `http://192.168.1.254:8123/dashboard-homelab/0?kiosk` (see
`/usr/local/bin/kiosk-session.sh` on yoga-node). That view shows the Vivint doorbell, Vivint driveway,
Wyze 1 and Wyze 2 through their Frigate camera entities. Those entities have no stream source in HA,
so `camera_view: live` is MJPEG from Frigate's low-resolution detect streams, about 5 fps: the
lightest live option for yoga-node's tight RAM. When `input_boolean.kiosk_show_stats` is on, the grid is
replaced by the Grafana "Pods 4 Golden Signals (Kiosk Display)" dashboard and a bar showing the
number of firing alerts.

- Grafana's `ha-kiosk` contact point (`k8s/monitoring/values-grafana.yaml`) posts every Homelab alert
  notification to `/api/webhook/<kiosk_alert_webhook_id>`.
- Tap a camera: show the stats. Hold a camera: its more-info dialog. Tap the bar: back to cameras.
- A manual flip with nothing firing returns to the cameras after 10 minutes.

### Install

1. Generate one random ID and store it in both places (do not commit it; the repo is public):
   - `/config/secrets.yaml`: `kiosk_alert_webhook_id: "<id>"`
   - GitHub: `gh secret set KIOSK_ALERT_WEBHOOK_ID` (paste the same value)
2. Copy the files and reload:

   ```sh
   scp hosts/homeassistant/kiosk_flip.yaml hosts/homeassistant/dashboard-homelab.json hosts/homeassistant/lovelace_save.py homeassistant:/tmp/
   ssh homeassistant
   cp /tmp/kiosk_flip.yaml /config/packages/
   ha core check
   # First install: restart Core. This package is the only YAML `template:` config, so the
   # template integration (and its template.reload action) does not exist until a restart.
   # Later edits to the package: `template.reload` + `automation.reload` are enough.
   ha core restart
   cp /config/.storage/lovelace.dashboard_homelab /config/lovelace.dashboard_homelab.bak
   python3 /tmp/lovelace_save.py dashboard-homelab /tmp/dashboard-homelab.json
   ```

   Then restart the kiosk browser so it loads the new page: on yoga-node,
   `sudo systemctl start kiosk-restart.service`.

3. Merge the PR so CI creates the `grafana-kiosk` Secret and the `ha-kiosk` contact point.

### Test

From the add-on, against HA's LAN address (the Supervisor proxy answers 401 to webhooks). HA
answers 200 even for an unregistered webhook ID, so check `sensor.kiosk_firing_alerts`, not the code:

```sh
ID=$(sed -n 's/^kiosk_alert_webhook_id: *"\(.*\)"/\1/p' /config/secrets.yaml)
curl -s -X POST -H 'Content-Type: application/json' http://192.168.1.254:8123/api/webhook/$ID \
  -d '{"groupKey":"test","status":"firing","alerts":[{"status":"firing"}]}'      # kiosk -> Grafana
curl -s -X POST -H 'Content-Type: application/json' http://192.168.1.254:8123/api/webhook/$ID \
  -d '{"groupKey":"test","status":"resolved","alerts":[{"status":"resolved"}]}'  # kiosk -> cameras
```

Verified 2026-12-02: firing -> sensor 1, kiosk on Grafana; resolved -> sensor 0, back to cameras.
On yoga-node the kiosk holds 5 connections to HA in camera view (WebSocket + 4 MJPEG streams), and
the streams close while Grafana is shown. Chromium used about 1.1 GiB just after a restart.

If `sensor.kiosk_firing_alerts` is ever stuck above 0 (a missed resolved notification), fire the
event `kiosk_alerts_clear` from Developer tools > Events.

### Rollback

`python3 /tmp/lovelace_save.py dashboard-homelab` prints the live config. To restore the old
full-screen Grafana page, save `{"strategy": {"type": "iframe", "url": "<the Grafana URL in
dashboard-homelab.json>"}}`, and delete `/config/packages/kiosk_flip.yaml`.

### Not covered

If Grafana itself (or kube2, where it runs) is down, no alert is sent and the kiosk stays on the
cameras. That is the same single-point gap described in the README's monitoring section.
