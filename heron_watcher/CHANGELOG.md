# Changelog

## 0.1.6 (1 Jan 2027)
Fixes from the 1 Jan decoy test, where Frigate saw the decoy but no alert came:
- CLIP now checks a crop of Frigate's **live frame** around the bird, with the event snapshot as a fallback. Every retry sees a fresh picture (all 5 checks had reused one snapshot with a person in it, scoring 0.73). Events Frigate never made a snapshot for (objects it never saw move) can now be checked too. A decoy at the far coping got its only snapshot as it was lifted away (CLIP 0.98, event ended 1.4 s later, no alert). `snapshot_only: true` restores the old behaviour.
- **Dwell is counted by the clock as well**, so a bird whose Frigate updates stop once it stands still still becomes a candidate.
- **Heron streak carry-over** (`carry_streak_s`, 30 s): when Frigate loses a still bird and starts a new event at the same spot, the new event keeps the heron count. (At the far coping the decoy was picked up as four short events, 1–27 s apart, each starting the count from zero.)
- The log line says which picture was used: `(live)` or `(snapshot)`.

## 0.1.5 (23 Dec 2026)
- `trust_sub_label` (default false): Frigate's species label alone no longer triggers while CLIP is available. Frigate had labelled a woodpigeon "Great Blue Heron".

## 0.1.4 (20 Dec 2026)
- `init: true` and a SIGTERM handler: publishes `offline` and stops in under 1 s. Before this it was force-killed after 10 s (exit 137).

## 0.1.3 (20 Dec 2026)
- `clip_threshold` 0.6 → 0.85, after a woodpigeon scored 0.76.
- `verify_confirmations` (default 2): needs heron verdicts on crops in a row.
- Woodpigeon prompts added to the CLIP alternatives.

## 0.1.2 (18 Dec 2026)
- Events stay tracked for 4 h, so a heron standing still isn't dropped.
- No retrigger once the bird has left the zone.
- `min_area` 5000 for 1920x1440 detect, and the CLIP model left out of backups.

## 0.1.0–0.1.1 (Dec 2026)
- First versions: Frigate events → zone, size and dwell checks → CLIP or Frigate label → MQTT trigger, with HA discovery.
