# Field notes

What was learned setting this up on a real pond, December 2026.

## Hardware

- **Camera:** Annke I51DE (C500), 5 MP, H.264, IR night vision.
  - Main stream: 2560x1920 at 6 fps, 4 Mbit/s, keyframe every 12 frames.
  - The sub-stream tops out at 640x480, too small for a heron across the pond. Detection runs on the main stream, scaled to 1920x1440 at 3 fps.
  - Channel 103 isn't a separate stream: it mirrors 101.
- **Network:** TP-Link powerline adaptors (TL-PA411). About 2–3.5 Mbit/s sustained, no stalls, longest gap about 200 ms. Plenty of headroom.
- **HA box:** Intel HD 4600 with VAAPI decoding (`preset-vaapi`, `LIBVA_DRIVER_NAME=i965`), and no Coral.
  - Frigate uses about 6% CPU at night and about 20% in the day while tracking birds.
  - heron_watcher is about 0% when idle.

## Camera settings

- Frigate logs in as a camera user with the Viewer role and live view only. Setting changes are refused (403), so the admin password isn't stored in Frigate.
- NTP plus UK DST on the camera, so the burnt-in time matches.
- Turned off on the camera: cloud (EZVIZ), UPnP, smart codec and its own motion detection.

## Frigate

- **Port clash:** the go2rtc add-on and Frigate both want port 8555 (WebRTC). Clear Frigate's host port for 8555.
- **Motion masks:** timestamp, treetops, open water and the waterfall. Moving water and IR grain kept motion detection busy. Masking the water cut night CPU from about 30% to 6%.
- **Zone:** `pond_edge` covers the rim and the lawn side, where herons arrive, not the patio. Zones and object masks test the bottom-centre of the box, the feet.
- **Bird classification** (Frigate's species sub-label) is US-trained and unreliable here. It gave a woodpigeon as "Great Blue Heron", plus "American Robin" and "Belted Kingfisher". Hence CLIP.

## Decoy tests (18 Dec)

A plastic heron decoy moved round the pond, detected as `bird`:

| Spot | Frigate score |
|---|---|
| Near-left edge | 97% |
| Far side | 96% |
| Far-right corner, under a shrub | 73%, brief (herons unlikely there) |

At night on IR, CLIP scored the decoy 0.98–0.99 as a heron. Once it got past a tight object mask around its feet, it triggered twice, so the whole chain works in the dark. The decoy was then removed from the garden.

## False triggers and fixes

| Date | What | Fix |
|---|---|---|
| 20 Dec 15:09 | Woodpigeon from above, CLIP 0.76 (threshold was 0.6): alert sent | 0.1.3: threshold 0.85, 2 verdicts in a row, pigeon prompts |
| 22 Dec 11:44 | Woodpigeon labelled "Great Blue Heron" by Frigate (didn't fire) | 0.1.5: Frigate's label alone not trusted |

Results after the fixes:

| Period | Bird events | CLIP checks | Highest score |
|---|---|---|---|
| 20–23 Dec | 49 | 25 | 0.12 |
| 21–26 Dec | 39 visits checked | all rejected | 0.12 |
| 26–28 Dec | 38 (plus 7 visiting dogs) | 19 visits, all rejected | 0.04 |

No real heron yet.

![Crops as CLIP saw them, with their heron scores](images/clip-verdicts.jpg)

The top row shows the decoy at night (18 Dec, triggered), the decoy by day on the far coping (1 Jan, 0.98, but no alert: see "The 0.98 that didn't alert" below) and the 20 Dec woodpigeon. The bottom row shows typical rejected birds from 30–31 Dec. Frigate labelled the last one a "Mourning Dove", a North American bird.

## Decoy test, 1 Jan 2027 (daylight, then rain)

**Lesson:** testing isn't easy, even with a decoy. Frigate needs to see movement, both to look for an object and to snapshot it. A plastic heron put down and left still often gets neither. A real heron moves as it arrives, so this won't be a problem with a non-plastic one!

![The one alert of the day: Frigate's detection, the CLIP crop and the timeline from placing to phone](images/decoy-alert-timeline.jpg)

| Placing | Frigate | CLIP | Alert |
|---|---|---|---|
| Far left, lawn side | bird 0.81, in zone within 1 s | 0.97, 0.97 | Yes: trigger 18 s after placing, phone about 33 s |
| Far middle, partly hidden | not recognised | – | No |
| Far coping by the waterfall | 0.97 after a nudge, tracked for 9 min | never checked: no snapshot (Frigate never saw it move) | No |
| Far coping, lifted and put back | 0.73–0.92; four short events | 0.98 once, only as it was lifted away (see below) | No |
| Far-left edge, slid in | up to 0.91 | 0.73 ×5, all on one snapshot with a person in it | No |
| Near rim | not recognised | – | No |
| Far-right coping | not recognised | – | No |

### The 0.98 that didn't alert

The far-coping crop in the CLIP sheet above scored 0.98 but sent no alert. From the logger, which recorded every Frigate update:

| Time | Frigate | heron_watcher |
|---|---|---|
| 13:52:49–13:53:37 | The decoy, put back by the waterfall, is picked up three times in a row. Each event lasts 3–10 s (gaps of 1 s and 27 s). Every update: no snapshot, never seen moving. | Waits for a snapshot, so no check |
| 13:54:18 | A fourth event, still with no snapshot | No check |
| 13:54:27 | It sees the decoy **move** (it was being lifted to carry it to the far-left edge) and takes its first snapshot | CLIP: heron **0.98**. One of the 2 in a row needed. |
| 13:54:28 | The event ends as the decoy leaves | The second check never happens |

**Why:** Frigate only makes a snapshot for an object once it has seen it move. It treats a thing that's still from the start like a statue. 0.1.5 waited for that snapshot, so a decoy (or a heron) that Frigate first recognised while it stood still was never checked. The one snapshot came as the decoy was taken away. The short, broken-up events didn't help either: each new event started the count from zero.

**What 0.1.6 does about it:**
- **It checks a crop of Frigate's live frame** and doesn't wait for a snapshot. It would have started checking about 2 s into the 13:52:49 event. At 0.97–0.98 twice, that's a trigger within about 10 s.
- **Carry-over:** a new event overlapping one that ended less than 30 s before keeps the heron count. That bridges the 1 s and 27 s gaps above. It wouldn't have bridged the 61 s before the far-left placement, but that was a new spot anyway.
- **Dwell is counted by the clock too,** so a bird whose updates stop once it's still still qualifies.

Fixed in heron_watcher 0.1.6: checks a live-frame crop (a fresh picture each retry, no snapshot needed), counts dwell by the clock, and carries the heron count across Frigate's dropouts. The water motion mask's near edge was also pulled up so the near rim isn't masked. What's left is Frigate's detector missing the decoy at cluttered or distant spots. A larger model (YOLOX) or a lower bird threshold are the next steps if that matters.

## Deterrents tried

- **Eufy S120 solar wall-light camera** (via a HomeBase): its light works from the Eufy app, but the HomeBase refuses HA's command ("Home_Base refused the change"). Left out for now.
- **Eufy Floodlight Cam E:** works, and used for the night flash.
- **Sound:** Eufy cameras can't play sound files (talkback is the browser microphone only). A Google Nest speaker is planned. With dogs nearby, avoid bark sounds.
