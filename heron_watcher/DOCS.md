# Heron Watcher

Listens to Frigate's `frigate/events` over MQTT, decides whether a tracked `bird` is a heron, and publishes `heron_scarer/trigger` for a Home Assistant automation. The project README covers the whole setup.

## Options

| Option | Default in config.yaml | Meaning |
|---|---|---|
| `frigate_url` | `http://ccab4aaf-frigate:5000` | Frigate API, used to fetch snapshots for CLIP. This is the Frigate add-on's internal address. |
| `cameras` | `[pond]` | Frigate cameras to watch. Empty means all of them. |
| `zones` | `[pond_edge]` | The bird must be in one of these zones. Empty means anywhere. |
| `min_score` | 0.45 | Lowest Frigate score for the bird |
| `min_area` | 5000 | Smallest box in detect pixels (1920x1440 here). Drops sparrow-sized birds; a distant heron decoy was about 11,000. |
| `min_dwell_s` | 2 | Seconds tracked before it's considered |
| `verifier` | `clip` | `clip`, or `none` to rely on Frigate's species label |
| `clip_threshold` | 0.85 | CLIP heron score needed (0.6 let a woodpigeon through at 0.76) |
| `verify_confirmations` | 2 | Heron verdicts needed in a row. A "not heron" verdict resets the count. |
| `retrigger_s` | 60 | Least time between triggers |
| `accept_unverified` | false | Trigger on zone, size and dwell alone if no verifier is available |
| `trust_sub_label` | false | Let a Frigate species label of heron/egret/bittern trigger without CLIP |
| `carry_streak_s` | 30 | A new Frigate event overlapping one that ended within this many seconds keeps its heron count |
| `snapshot_only` | false | true: wait for Frigate's snapshot and check only that. false: check a crop of the live frame (fresh each retry), falling back to the snapshot |
| `crop_pad` | 0.3 | Margin round the bird's box in the live crop, as a fraction of the box size |
| `heron_pattern` | `heron\|ardea\|egret\|bittern` | Regex for the Frigate species label |
| `sub_label_min_score` | 0.5 | Lowest score for that label |
| `clip_model` | `openai/clip-vit-base-patch32` | Hugging Face model |
| `save_crops_dir` | `/share/heron_scarer/crops` | Saves each crop CLIP judged (up to 500). Blank turns it off. |
| `mqtt_host/port/username/password` | from the Supervisor | Set a username and password to use its own broker login |
| `log_level` | INFO | DEBUG shows every decision |

Options saved in the Configuration tab override these defaults. After an update that changes a default, set the new value there.

## MQTT

| Topic | Payload |
|---|---|
| `heron_scarer/trigger` | `{"event_id": "...", "camera": "pond", "reason": "verifier:heron", "confidence": 0.97}`. `reason` is `verifier:<label>`, `frigate:<species>` (trusted label) or `heuristic` (accept_unverified). |
| `heron_scarer/last` | Same as the last trigger (retained). Becomes `sensor.heron_scarer_last_heron`. |
| `heron_scarer/present` | `ON`/`OFF` (retained). Becomes `binary_sensor.heron_scarer_heron_present`. |
| `heron_scarer/status` | `online`/`offline` (retained, availability) |

## Resources

About 0% CPU when idle. A CLIP check takes about a second of CPU. Loading the model at start-up briefly uses about 30%. The image is about 1.5 GB, and the model (about 600 MB) is cached in `/data/hf`, which is left out of backups.
