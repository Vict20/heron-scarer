# Heron Scarer

> **Status: under development.** It's been running since 18 Dec 2026, but a real heron is yet to pay us a visit, so everything here has so far been proven only with a plastic decoy.

Spots a heron at a garden pond with an IP camera, confirms it really is a heron, fires a phone alert through Home Assistant and has the potential to fire a deterrent of your choice. See later for ideas.

```
IP camera ─RTSP─▶ Frigate ─bird events (MQTT)─▶ heron_watcher ─heron_scarer/trigger─▶ HA automation
                  (object                       zone, size, dwell                     ├─▶ script.heron_deter (lights, later sound and whatever I can think up ;-))
                   detection)                   + CLIP "is it a heron?"               └─▶ phone alert with snapshot
```

![The pond camera's view with the zone, motion masks and a woodpigeon detection that CLIP rejected](docs/images/detection-example.jpg)

Designed from the ground up as an effective detector of this occasional unwelcome visitor to the pond. It has to be reliable and minimise false alerts. It must be able to trigger a scaring mechanism, the design of which I'm yet to finalise!

It has run since 18 Dec 2026 on a Home Assistant OS box (Intel HD 4600, no Coral). It has caught a heron decoy day and night. Since the 20 Dec fixes it has had no false alarms: every pigeon and other bird was rejected (see [docs/field-notes.md](docs/field-notes.md)).

![Decoy test, 1 Jan 2027: detection to phone alert in about 33 s](docs/images/decoy-alert-timeline.jpg)

## What's here

| Path | What it is |
|---|---|
| `heron_watcher/` | HA add-on (also runs as a plain Docker image): decides "heron or not" and tells HA over MQTT. See its [DOCS.md](heron_watcher/DOCS.md). |
| `repository.yaml` | Makes this repo an HA add-on repository |
| `frigate/pond-camera.yml` | The Frigate config in use (MQTT, camera, detect, masks, zone), with passwords and the camera IP as placeholders |
| `homeassistant/packages/heron_scarer.yaml` | Arm switch, deterrent script, automation and phone alert |
| `homeassistant/scripts/notify_phone.yaml` | The phone-alert helper script the package calls |
| `docs/field-notes.md` | Camera setup, decoy tests, false triggers and how they were fixed |

## How a heron is confirmed

A Frigate `bird` event counts only if **all** of these hold:

- on a listed camera (`pond`), with its feet (bottom of the box) inside a listed zone (`pond_edge`)
- Frigate score ≥ `min_score` and box ≥ `min_area` pixels, so small birds don't count
- tracked for ≥ `min_dwell_s` seconds, so a bird flying through doesn't count

Then **CLIP** (a zero-shot image model, run on the add-on's CPU) takes a crop of Frigate's live frame around the bird (falling back to Frigate's snapshot) and compares it with 4 heron/egret prompts against 13 alternatives: duck, goose, gull, pigeons (including a woodpigeon seen from above), crow, small bird, cat, fox, person, plant and garden ornament (`app/verifier.py`). It must score ≥ `clip_threshold` (0.85) on `verify_confirmations` (2) crops **in a row**. It retries every 4 s, up to 5 times, on a fresh frame each time. If Frigate loses the bird and starts a new event at the same spot within 30 s, the heron count carries over.

![CLIP verdicts on real crops: heron decoy 0.98 at night and by day, woodpigeon 0.76 (the one false alarm, now blocked), other birds 0.01–0.08 (rejected)](docs/images/clip-verdicts.jpg)

The daytime 0.98 sent no alert: Frigate only made a snapshot as the decoy was lifted away, and 0.1.5 waited for one. 0.1.6 checks the live frame instead. See [The 0.98 that didn't alert](docs/field-notes.md#the-098-that-didnt-alert).

Frigate's own bird-species label is **not** trusted by default (`trust_sub_label: false`): here it called a woodpigeon a "Great Blue Heron". Without CLIP (`verifier: none`) the add-on falls back to that label.

Once it's confirmed, the add-on publishes `heron_scarer/trigger`. It triggers again every `retrigger_s` (60 s) while the heron is still in the zone, and never more often than that. A heron that stands still stays "present" for up to 4 hours.

## Setup (Home Assistant OS)

1. **MQTT:** install the Mosquitto broker add-on and set up the MQTT integration. Give Frigate and heron_watcher their own HA users (local only) for the broker.
2. **Camera:** nothing special, dome or bullet, mount it as best as you can for your local environment, looking down on the edge where herons stand. In my case I have an end wall of an outhouse part of the building with power inside. This install uses an Annke I51DE (C500, 5 MP I got cheap on eBay for £23) on a powerlan connection in my case. Give the camera a view-only user for Frigate, set NTP and DST, and turn off its cloud, UPnP and its own motion detection.
3. **Frigate 0.16+:** merge `frigate/pond-camera.yml` into your config and fill in the placeholders. Then redraw the zone and masks for your view in the Frigate UI (Settings → Masks / Zones). Notes on each setting are in the file.
4. **heron_watcher add-on** (amd64 tested; **aarch64 untested, reports welcome**), either:
   - **As a local add-on:** copy `heron_watcher/` to `/addons/heron_watcher` (Samba share `addons`). Then Add-on Store → ⋮ → *Check for updates*, and install it from **Local add-ons**.
   - **From this repo:** Add-on Store → ⋮ → Repositories → add `https://github.com/Vict20/heron-scarer`, then install **Heron Watcher** from the list.

   **Raspberry Pi 4/5, HA Green or HA Yellow (aarch64):** it should build, but nobody has tried it yet. Expect a slow first build, and a CLIP check taking a few seconds rather than about one, which is still fine for this job. If you try it, please open an issue saying how it went.

   The first build takes several minutes. The image is about 1.5 GB, and the CLIP model (about 600 MB) downloads on first start into the add-on's data folder, which is left out of backups. Set the MQTT user and the options in the Configuration tab, then start it.
5. **Home Assistant:**
   - Enable packages in `configuration.yaml`:
     ```yaml
     homeassistant:
       packages: !include_dir_named packages
     ```
   - Copy the package to `/config/packages/`, and add `notify_phone` to `scripts.yaml`.
   - Replace the light entities in `script.heron_deter` with yours.
   - Restart HA, then turn on `input_boolean.heron_scarer_armed`.

To update the add-on, bump `version` in `heron_watcher/config.yaml`, copy the folder over, then Add-on Store → ⋮ → *Check for updates* → Update. Options saved in the Configuration tab override the defaults in `config.yaml`, so change new values there.

### Plain Docker (outside HAOS)

```bash
docker build -t heron_watcher heron_watcher
docker run -d --name heron_watcher --restart unless-stopped \
  -e HERON_MQTT_HOST=192.168.1.10 -e HERON_MQTT_USERNAME=... -e HERON_MQTT_PASSWORD=... \
  -e HERON_FRIGATE_URL=http://192.168.1.10:5000 \
  -e HERON_CAMERAS=pond -e HERON_ZONES=pond_edge -e HERON_CLIP_THRESHOLD=0.85 \
  -v heron_data:/data -v $PWD/crops:/share/heron_scarer/crops heron_watcher
```

Every option in `heron_watcher/app/config.py` can be set as `HERON_<OPTION>`.

## What HA gets

| Entity / topic | Meaning |
|---|---|
| `binary_sensor.heron_scarer_heron_present` | On while a confirmed heron is in view (MQTT discovery) |
| `sensor.heron_scarer_last_heron` | Time of the last trigger, with the event, reason and confidence as attributes |
| `heron_scarer/trigger` | One JSON message per trigger: `{"event_id","camera","reason","confidence"}` |
| `heron_scarer/status` | `online` / `offline` (retained) |

## Tuning

### Testing with a decoy

Testing isn't easy, even with a decoy. Frigate only looks for objects where it sees **movement**, and it only makes a snapshot of an object once it has seen that object move. A plastic heron that's put down and left stock-still may never be detected, or may be detected but treated like a statue. A real heron walks or flies in, so Frigate sees it move, and that won't be a problem with a non-plastic heron!

For a fair test:
- Carry the decoy in slowly while in view, and slide it a few centimetres once it's standing, as a heron walking up would.
- Step out of view, and don't lift it again until the alert has come.
- Leave at least a minute between placings: triggers are at least 60 s apart.
- Keep its feet on the grass or the rim, inside the zone.

See the [1 Jan 2027 decoy test](docs/field-notes.md#decoy-test-1-jan-2027-daylight-then-rain) for what happens when you don't.

- Run it **disarmed** at first. Every CLIP decision saves its crop to `/share/heron_scarer/crops/` as `<time>_<heron|other>_<score>_<event>.jpg`. Use the crops to set `clip_threshold`, `min_area` and the zone.
- Mask moving water, treetops and the timestamp for **motion** only. Never put an object mask where a heron would stand.
- Check the night (IR) image. Here, IR graininess on the water set off motion until the water was masked.
- `log_level: DEBUG` shows every decision.

## Deterrent notes

- In use now: at night, the back-garden floodlight flashes 3 times and then stays on for 18 s, plus a phone alert with Frigate's snapshot.
- Ideas: a water jet (a sprinkler on a solenoid valve behind a smart relay) works best apparently but complicated to plumb in my case. Sound and light help, but herons get used to them, so vary what you use. I have a Eufy security light, the siren of which could be activated for a few seconds as an initial trial. I'm also considering a jailbroken smart speaker protected from the elements which will play random dog barks / shouts / clapping etc . Also worth doing: a line 20–30 cm above the water round the edge, and fish refuges.
- Herons are protected in the UK, EU and US. Scaring them is legal; harming or trapping them is not.

## Development

```bash
cd heron_watcher
python -m unittest tests.test_logic -v
```

`app/logic.py` holds all the decisions and has no I/O, so it's tested on its own. `main.py` does MQTT and HTTP, and `verifier.py` runs CLIP.

## Licence

MIT. See [LICENSE](LICENSE).
