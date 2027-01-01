"""Pure decision logic: turns Frigate event messages into heron decisions.

No I/O here, so it can be unit-tested. The caller feeds it Frigate MQTT
messages (`handle`), verifier results (`verified`) and clock ticks (`tick`),
and acts on the returned actions.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class Settings:
    cameras: list[str] = field(default_factory=list)   # empty = all cameras
    labels: list[str] = field(default_factory=lambda: ["bird"])
    zones: list[str] = field(default_factory=list)     # empty = whole frame
    min_score: float = 0.6          # Frigate top_score needed
    min_area: int = 1500            # bounding-box pixels (detect resolution)
    min_dwell_s: float = 2.0        # object must be tracked this long
    heron_pattern: str = r"heron|ardea|egret|bittern"
    sub_label_min_score: float = 0.5
    # Frigate's bird classifier is trained mostly on American birds and called a
    # woodpigeon "Great Blue Heron" (22 Dec 2026). False: its heron label alone
    # never triggers while a verifier is running; CLIP must agree. (With no
    # verifier, the label is all there is, so it is trusted.)
    trust_sub_label: bool = False
    verify_interval_s: float = 4.0  # gap between verifier calls for one event
    max_verifications: int = 5      # give up on an event after this many checks
    # Heron verdicts needed IN A ROW from the verifier before triggering, so a
    # one-off misjudgement (a woodpigeon seen from above scored 0.76, 20 Dec
    # 2026) can't fire the deterrent. A "no" resets the count.
    verify_confirmations: int = 2
    retrigger_s: float = 60.0       # min gap between triggers (all events)
    accept_unverified: bool = False # no verifier: trust size/zone/dwell alone
    # Frigate always sends "end" when an object leaves, so this is only a
    # safety net. Frigate sends few updates for a bird standing still, so it
    # must be long: a heron can stand motionless at the edge for an hour.
    stale_s: float = 4 * 3600.0     # forget events with no update for this long
    # Frigate often loses a distant, still bird for a moment and starts a new
    # event for it (1 Jan 2027 decoy test). A new event on the same camera whose
    # box overlaps one that ended this recently keeps its heron streak.
    carry_streak_s: float = 30.0
    # True: only verify once Frigate has a snapshot (old behaviour). False: the
    # verifier crops Frigate's live frame, so an event without a snapshot (a
    # bird Frigate never saw move) can still be checked.
    snapshot_only: bool = False


# --- actions returned to the caller -------------------------------------
@dataclass
class Verify:
    event_id: str
    camera: str
    after: dict


@dataclass
class Trigger:
    event_id: str
    camera: str
    reason: str
    confidence: float


@dataclass
class Presence:
    present: bool


@dataclass
class _Event:
    id: str
    camera: str
    after: dict
    last_seen: float
    confirmed: bool = False
    reason: str = ""
    confidence: float = 0.0
    verify_count: int = 0
    verify_pending: bool = False
    heron_streak: int = 0
    last_verify: float = float("-inf")


def parse_sub_label(sub) -> tuple[Optional[str], Optional[float]]:
    """Frigate gives sub_label as null, "name" or ["name", score]."""
    if not sub:
        return None, None
    if isinstance(sub, (list, tuple)):
        name = sub[0] if sub else None
        score = float(sub[1]) if len(sub) > 1 and sub[1] is not None else None
        return name, score
    return str(sub), None


def boxes_overlap(a, b) -> bool:
    """True if two [x1, y1, x2, y2] boxes overlap at all."""
    if not a or not b:
        return False
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def crop_rect(box, detect_size, image_size, pad: float = 0.3,
              min_side: int = 96) -> Optional[tuple[int, int, int, int]]:
    """Square crop around a Frigate box, scaled from detect to image pixels.

    box is [x1, y1, x2, y2] in detect pixels; detect_size and image_size are
    (width, height). Returns (left, top, right, bottom) clamped to the image,
    or None if the box is empty or off the image.
    """
    if not box or not detect_size or not image_size:
        return None
    sx = image_size[0] / detect_size[0]
    sy = image_size[1] / detect_size[1]
    x1, y1, x2, y2 = box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy
    if x2 <= x1 or y2 <= y1:
        return None
    side = max(x2 - x1, y2 - y1) * (1 + 2 * pad)
    side = min(max(side, min_side), image_size[0], image_size[1])
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    left = min(max(cx - side / 2, 0), image_size[0] - side)
    top = min(max(cy - side / 2, 0), image_size[1] - side)
    if left >= image_size[0] or top >= image_size[1]:
        return None
    return int(left), int(top), int(left + side), int(top + side)


def box_area(after: dict) -> float:
    if after.get("area"):
        return float(after["area"])
    box = after.get("box") or [0, 0, 0, 0]
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


class Tracker:
    def __init__(self, settings: Settings, has_verifier: bool,
                 clock: Callable[[], float] = time.time):
        self.s = settings
        self.has_verifier = has_verifier
        self.clock = clock
        self.events: dict[str, _Event] = {}
        self.present = False
        self.last_trigger = float("-inf")
        # (ended_at, camera, box, heron_streak, confirmed) of recent events
        self._recent: list[tuple[float, str, list, int, bool]] = []
        self._heron_re = re.compile(settings.heron_pattern, re.IGNORECASE)

    # -- candidate filter --------------------------------------------------
    def candidate(self, after: dict, now: float) -> tuple[bool, str]:
        s = self.s
        if after.get("label") not in s.labels:
            return False, "label"
        if s.cameras and after.get("camera") not in s.cameras:
            return False, "camera"
        if after.get("false_positive"):
            return False, "false_positive"
        score = after.get("top_score") or after.get("score") or 0
        if score < s.min_score:
            return False, "score"
        if box_area(after) < s.min_area:
            return False, "area"
        if s.zones and not set(after.get("current_zones") or []) & set(s.zones):
            return False, "zone"
        # Frigate stops sending updates for a bird that stands still, so judge
        # dwell by the clock too, not only by the last frame time it sent.
        seen_at = max(after.get("frame_time") or 0, now)
        if seen_at - (after.get("start_time") or seen_at) < s.min_dwell_s:
            return False, "dwell"
        return True, ""

    def is_heron_name(self, name: Optional[str]) -> bool:
        return bool(name) and bool(self._heron_re.search(name))

    # -- inputs ------------------------------------------------------------
    def handle(self, msg: dict) -> list:
        now = self.clock()
        after = msg.get("after") or {}
        eid = after.get("id")
        if not eid:
            return []
        if msg.get("type") == "end":
            old = self.events.pop(eid, None)
            if old and (old.heron_streak or old.confirmed):
                self._recent.append((now, old.camera, old.after.get("box"),
                                     old.heron_streak, old.confirmed))
            return self._presence_actions()

        ev = self.events.get(eid)
        if ev is None:
            ev = _Event(id=eid, camera=after.get("camera", ""), after=after,
                        last_seen=now)
            self._inherit(ev, now)
            self.events[eid] = ev
        ev.after, ev.last_seen = after, now

        actions = self._evaluate(ev, now)
        return actions + self._presence_actions()

    def _inherit(self, ev: _Event, now: float) -> None:
        """A new event where a heron-ish event just ended takes over its streak."""
        self._recent = [r for r in self._recent
                        if now - r[0] <= self.s.carry_streak_s]
        for i, (_t, cam, box, streak, confirmed) in enumerate(self._recent):
            if cam == ev.camera and boxes_overlap(box, ev.after.get("box")):
                # A confirmed heron still needs one fresh heron verdict.
                ev.heron_streak = (max(streak, self.s.verify_confirmations - 1)
                                   if confirmed else streak)
                del self._recent[i]
                return

    def verified(self, event_id: str, is_heron: bool, confidence: float,
                 label: str = "") -> list:
        now = self.clock()
        ev = self.events.get(event_id)
        if ev is None:
            return []
        ev.verify_pending = False
        ev.verify_count += 1
        ev.last_verify = now
        ev.heron_streak = ev.heron_streak + 1 if is_heron else 0
        actions = []
        if (not ev.confirmed
                and ev.heron_streak >= max(1, self.s.verify_confirmations)):
            actions += self._confirm(ev, f"verifier:{label or 'heron'}",
                                     confidence, now)
        return actions + self._presence_actions()

    def tick(self) -> list:
        """Call every second or so: retriggers and stale-event cleanup."""
        now = self.clock()
        for eid in [e.id for e in self.events.values()
                    if now - e.last_seen > self.s.stale_s]:
            del self.events[eid]
        actions = []
        for ev in self.events.values():
            if ev.confirmed:
                actions += self._maybe_trigger(ev, now)
            else:
                actions += self._evaluate(ev, now)
        return actions + self._presence_actions()

    # -- internals ---------------------------------------------------------
    def _evaluate(self, ev: _Event, now: float) -> list:
        if ev.confirmed:
            return self._maybe_trigger(ev, now)
        ok, _why = self.candidate(ev.after, now)
        if not ok:
            return []

        name, score = parse_sub_label(ev.after.get("sub_label"))
        trust = self.s.trust_sub_label or not self.has_verifier
        if trust and self.is_heron_name(name) and (
                score is None or score >= self.s.sub_label_min_score):
            return self._confirm(ev, f"frigate:{name}",
                                 score if score is not None else 1.0, now)

        if self.has_verifier:
            if (not ev.verify_pending
                    and ev.verify_count < self.s.max_verifications
                    and now - ev.last_verify >= self.s.verify_interval_s
                    and (not self.s.snapshot_only
                         or ev.after.get("has_snapshot", True))):
                ev.verify_pending = True
                return [Verify(ev.id, ev.camera, dict(ev.after))]
            return []

        if self.s.accept_unverified:
            return self._confirm(ev, "heuristic",
                                 float(ev.after.get("top_score") or 0), now)
        return []

    def _confirm(self, ev: _Event, reason: str, confidence: float,
                 now: float) -> list:
        ev.confirmed, ev.reason, ev.confidence = True, reason, confidence
        return self._maybe_trigger(ev, now)

    def _in_zone(self, ev: _Event) -> bool:
        if not self.s.zones:
            return True
        return bool(set(ev.after.get("current_zones") or []) & set(self.s.zones))

    def _maybe_trigger(self, ev: _Event, now: float) -> list:
        if now - self.last_trigger < self.s.retrigger_s:
            return []
        # A confirmed heron that has walked out of the zone (e.g. onto the
        # lawn) keeps its event but should not keep firing the deterrent.
        if not self._in_zone(ev):
            return []
        self.last_trigger = now
        return [Trigger(ev.id, ev.camera, ev.reason, ev.confidence)]

    def _presence_actions(self) -> list:
        present = any(e.confirmed for e in self.events.values())
        if present != self.present:
            self.present = present
            return [Presence(present)]
        return []
