import unittest

from app.logic import (Presence, Settings, Tracker, Trigger, Verify,
                       crop_rect, parse_sub_label)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def event(eid="e1", typ="update", **kw):
    after = {
        "id": eid, "camera": "pond", "label": "bird", "top_score": 0.8,
        "box": [100, 100, 160, 220], "current_zones": ["pond_edge"],
        "start_time": 990.0, "frame_time": 1000.0, "has_snapshot": True,
        "sub_label": None,
    }
    after.update(kw)
    return {"type": typ, "after": after}


def kinds(actions):
    return [type(a) for a in actions]


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.s = Settings(cameras=["pond"], zones=["pond_edge"],
                          min_area=1500, min_dwell_s=2, retrigger_s=60)

    def tracker(self, verifier=True, **kw):
        for k, v in kw.items():
            setattr(self.s, k, v)
        return Tracker(self.s, has_verifier=verifier, clock=self.clock)

    def test_frigate_sub_label_heron_triggers(self):
        t = self.tracker(verifier=False)
        acts = t.handle(event(sub_label=["Grey Heron", 0.83]))
        self.assertEqual(kinds(acts), [Trigger, Presence])
        self.assertEqual(acts[0].reason, "frigate:Grey Heron")
        self.assertTrue(acts[1].present)

    def test_sub_label_heron_still_needs_verifier(self):
        # 22 Dec 2026: Frigate labelled a woodpigeon "Great Blue Heron"
        t = self.tracker()
        acts = t.handle(event(sub_label=["Great Blue Heron", 0.93]))
        self.assertEqual(kinds(acts), [Verify])
        self.assertEqual(t.verified("e1", False, 0.0, "pigeon"), [])
        self.assertFalse(t.present)

    def test_trust_sub_label_option(self):
        t = self.tracker(trust_sub_label=True)
        acts = t.handle(event(sub_label=["Grey Heron", 0.93]))
        self.assertEqual(kinds(acts), [Trigger, Presence])

    def test_low_score_sub_label_does_not_trigger(self):
        t = self.tracker(verifier=False)
        self.assertEqual(t.handle(event(sub_label=["Grey Heron", 0.2])), [])

    def test_filters(self):
        t = self.tracker()
        for kw in ({"label": "person"}, {"camera": "drive"},
                   {"top_score": 0.3}, {"box": [0, 0, 10, 10]},
                   {"current_zones": []}, {"start_time": 999.5},
                   {"false_positive": True}):
            self.assertEqual(t.handle(event(**kw)), [], kw)

    def test_verifier_flow(self):
        t = self.tracker()
        acts = t.handle(event())
        self.assertEqual(kinds(acts), [Verify])
        # no duplicate request while one is pending
        self.assertEqual(t.handle(event()), [])
        # first "heron" is not enough: needs 2 in a row
        self.assertEqual(t.verified("e1", True, 0.9, "heron"), [])
        self.clock.t += 5
        self.assertEqual(kinds(t.tick()), [Verify])
        acts = t.verified("e1", True, 0.9, "heron")
        self.assertEqual(kinds(acts), [Trigger, Presence])
        self.assertEqual(acts[0].reason, "verifier:heron")

    def test_no_resets_heron_streak(self):
        t = self.tracker()
        t.handle(event())
        self.assertEqual(t.verified("e1", True, 0.76, "heron"), [])   # pigeon fluke
        self.clock.t += 5
        t.tick()
        self.assertEqual(t.verified("e1", False, 0.01, "pigeon"), [])
        self.clock.t += 5
        t.tick()
        self.assertEqual(t.verified("e1", True, 0.9, "heron"), [])    # streak restarted
        self.assertFalse(t.present)

    def test_single_confirmation_setting(self):
        t = self.tracker(verify_confirmations=1)
        t.handle(event())
        self.assertEqual(kinds(t.verified("e1", True, 0.9)), [Trigger, Presence])

    def test_verifier_no_then_retry_then_give_up(self):
        t = self.tracker(max_verifications=2, verify_interval_s=4)
        t.handle(event())
        t.verified("e1", False, 0.1)
        self.assertEqual(t.handle(event()), [])        # too soon
        self.clock.t += 5
        self.assertEqual(kinds(t.tick()), [Verify])    # stationary bird: tick retries
        t.verified("e1", False, 0.1)
        self.clock.t += 5
        self.assertEqual(t.tick(), [])                 # gave up

    def test_retrigger_and_cooldown(self):
        t = self.tracker(verifier=False)
        t.handle(event(sub_label="Grey Heron"))
        self.clock.t += 30
        self.assertEqual(t.tick(), [])
        self.clock.t += 31
        self.assertEqual(kinds(t.tick()), [Trigger])
        # a second heron during cooldown does not fire again
        self.clock.t += 1
        self.assertEqual(kinds(t.handle(event("e2", sub_label="Heron"))), [])

    def test_end_clears_presence(self):
        t = self.tracker(verifier=False)
        t.handle(event(sub_label="Grey Heron"))
        acts = t.handle(event(typ="end"))
        self.assertEqual(kinds(acts), [Presence])
        self.assertFalse(acts[0].present)

    def test_accept_unverified(self):
        t = self.tracker(verifier=False, accept_unverified=True)
        self.assertEqual(kinds(t.handle(event())), [Trigger, Presence])
        t2 = Tracker(Settings(zones=["pond_edge"]), has_verifier=False,
                     clock=self.clock)
        self.assertEqual(t2.handle(event()), [])

    def test_stale_events_dropped(self):
        t = self.tracker(verifier=False)
        t.handle(event(sub_label="Grey Heron"))
        self.clock.t += self.s.stale_s + 1
        acts = t.tick()
        self.assertEqual(kinds(acts), [Presence])
        self.assertEqual(t.events, {})

    def test_still_heron_not_dropped_after_15_min(self):
        t = self.tracker(verifier=False)
        t.handle(event(sub_label="Grey Heron"))
        self.clock.t += 20 * 60                       # no updates: standing still
        self.assertEqual(kinds(t.tick()), [Trigger])  # still there, still fires
        self.assertTrue(t.present)

    def test_no_retrigger_after_leaving_zone(self):
        t = self.tracker(verifier=False)
        t.handle(event(sub_label="Grey Heron"))
        t.handle(event(sub_label="Grey Heron", current_zones=[]))
        self.clock.t += 61
        self.assertEqual(t.tick(), [])
        # back in the zone: fires straight away on that update
        self.assertEqual(kinds(t.handle(event(sub_label="Grey Heron"))), [Trigger])

    # -- 0.1.6: findings from the 1 Jan 2027 decoy test ---------------------
    def test_verifies_without_snapshot(self):
        # Frigate makes no snapshot for an object it never saw move
        t = self.tracker()
        self.assertEqual(kinds(t.handle(event(has_snapshot=False))), [Verify])

    def test_snapshot_only_waits_for_snapshot(self):
        t = self.tracker(snapshot_only=True)
        self.assertEqual(t.handle(event(has_snapshot=False)), [])
        self.assertEqual(kinds(t.handle(event(has_snapshot=True))), [Verify])

    def test_dwell_counts_by_clock_when_updates_stop(self):
        # last update came 0.5 s after the start, then Frigate went quiet
        t = self.tracker()
        self.assertEqual(t.handle(event(start_time=999.5)), [])
        self.clock.t = 1003.0
        self.assertEqual(kinds(t.tick()), [Verify])

    def test_streak_carried_to_new_event_at_same_spot(self):
        t = self.tracker()
        t.handle(event("e1"))
        self.assertEqual(t.verified("e1", True, 0.98, "heron"), [])
        t.handle(event("e1", typ="end"))
        self.clock.t += 5
        self.assertEqual(kinds(t.handle(event("e2", box=[110, 105, 165, 225]))),
                         [Verify])
        acts = t.verified("e2", True, 0.97, "heron")
        self.assertEqual(kinds(acts), [Trigger, Presence])

    def test_streak_not_carried_elsewhere_or_late(self):
        for box, wait in (([400, 400, 460, 520], 5), ([100, 100, 160, 220], 31)):
            self.clock.t = 1000.0
            t = self.tracker()
            t.handle(event("e1"))
            t.verified("e1", True, 0.98, "heron")
            t.handle(event("e1", typ="end"))
            self.clock.t += wait
            t.handle(event("e2", box=box, start_time=self.clock.t - 10,
                           frame_time=self.clock.t))
            self.assertEqual(t.verified("e2", True, 0.97, "heron"), [], box)

    def test_crop_rect(self):
        # detect 1920x1440, live frame at the same size: square, padded
        self.assertEqual(crop_rect([100, 100, 160, 220], (1920, 1440),
                                   (1920, 1440)),
                         (34, 64, 226, 256))
        # frame at half size: scaled down
        self.assertEqual(crop_rect([100, 100, 160, 220], (1920, 1440),
                                   (960, 720)),
                         (17, 32, 113, 128))
        # at the edge: shifted to stay on the image
        self.assertEqual(crop_rect([1900, 1400, 1920, 1440], (1920, 1440),
                                   (1920, 1440))[2:], (1920, 1440))
        self.assertIsNone(crop_rect([5, 5, 5, 9], (1920, 1440), (1920, 1440)))
        self.assertIsNone(crop_rect(None, (1920, 1440), (1920, 1440)))

    def test_parse_sub_label(self):
        self.assertEqual(parse_sub_label(None), (None, None))
        self.assertEqual(parse_sub_label("Heron"), ("Heron", None))
        self.assertEqual(parse_sub_label(["Heron", 0.7]), ("Heron", 0.7))


if __name__ == "__main__":
    unittest.main()
