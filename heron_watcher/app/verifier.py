"""Second-opinion check: is the bird Frigate found actually a heron?

Uses CLIP zero-shot image classification on a crop around the bird: from
Frigate's live frame by default (a fresh picture on every retry, and it works
when Frigate has no snapshot), else from Frigate's event snapshot.
torch/transformers are optional; if they are missing, `load_verifier`
returns None and the service relies on Frigate's own bird classification.
"""
from __future__ import annotations

import io
import logging
import os
import time
from pathlib import Path

import requests

from .logic import crop_rect

log = logging.getLogger(__name__)

POSITIVE = [
    "a photo of a heron",
    "a photo of a grey heron standing by a pond",
    "a photo of a heron flying",
    "a photo of an egret",
]
NEGATIVE = [
    "a photo of a duck",
    "a photo of a goose",
    "a photo of a seagull",
    "a photo of a pigeon",
    "a photo of a wood pigeon seen from above",
    "a photo of a grey pigeon on a lawn",
    "a photo of a crow",
    "a photo of a small garden bird",
    "a photo of a cat",
    "a photo of a fox",
    "a photo of a person",
    "a photo of a plant",
    "a photo of a garden ornament",
]


class ClipVerifier:
    def __init__(self, frigate_url: str, model: str, threshold: float,
                 save_dir: str = "", save_max: int = 500,
                 live_frame: bool = True, crop_pad: float = 0.3):
        from transformers import pipeline  # heavy import, deferred

        self.frigate_url = frigate_url.rstrip("/")
        self.threshold = threshold
        self.save_dir = Path(save_dir) if save_dir else None
        self.save_max = save_max
        self.live_frame = live_frame
        self.crop_pad = crop_pad
        self._detect_size: dict[str, tuple[int, int]] = {}
        log.info("Loading CLIP model %s (first run downloads it)", model)
        self.pipe = pipeline("zero-shot-image-classification", model=model,
                             device=-1)
        if self.save_dir:
            self.save_dir.mkdir(parents=True, exist_ok=True)

    def detect_size(self, camera: str) -> tuple[int, int]:
        """The camera's detect resolution from Frigate's config (cached)."""
        if camera not in self._detect_size:
            r = requests.get(f"{self.frigate_url}/api/config", timeout=10)
            r.raise_for_status()
            det = r.json()["cameras"][camera]["detect"]
            self._detect_size[camera] = (int(det["width"]), int(det["height"]))
        return self._detect_size[camera]

    def fetch_live_crop(self, camera: str, box) -> bytes:
        """Crop Frigate's latest frame around the bird's current box."""
        from PIL import Image

        r = requests.get(f"{self.frigate_url}/api/{camera}/latest.jpg",
                         params={"quality": 95}, timeout=10)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content))
        rect = crop_rect(box, self.detect_size(camera), img.size, self.crop_pad)
        if rect is None:
            raise ValueError(f"box {box} is not on the {img.size} frame")
        out = io.BytesIO()
        img.convert("RGB").crop(rect).save(out, "JPEG", quality=90)
        return out.getvalue()

    def fetch_crop(self, event_id: str) -> bytes:
        r = requests.get(
            f"{self.frigate_url}/api/events/{event_id}/snapshot.jpg",
            params={"crop": 1, "quality": 90, "bbox": 0}, timeout=10)
        r.raise_for_status()
        return r.content

    def verify(self, job) -> tuple[bool, float, str]:
        """job is a logic.Verify: event_id, camera and Frigate's latest 'after'."""
        from PIL import Image

        event_id = job.event_id
        jpg, source = None, "snapshot"
        if self.live_frame:
            try:
                jpg, source = self.fetch_live_crop(job.camera,
                                                   job.after.get("box")), "live"
            except Exception as e:  # noqa: BLE001
                log.info("Live crop failed for %s (%s); using the snapshot",
                         event_id, e)
        if jpg is None:
            jpg = self.fetch_crop(event_id)
        img = Image.open(io.BytesIO(jpg)).convert("RGB")
        results = self.pipe(img, candidate_labels=POSITIVE + NEGATIVE)
        scores = {r["label"]: r["score"] for r in results}
        heron = sum(scores[p] for p in POSITIVE)
        best = max(results, key=lambda r: r["score"])["label"]
        is_heron = heron >= self.threshold
        log.info("Event %s (%s): heron=%.2f best=%r -> %s", event_id, source,
                 heron, best, "HERON" if is_heron else "not heron")
        self._save(jpg, event_id, is_heron, heron)
        return is_heron, heron, best.removeprefix("a photo of ")

    def _save(self, jpg: bytes, event_id: str, is_heron: bool, score: float):
        """Keep crops so you can review mistakes and tune thresholds."""
        if not self.save_dir:
            return
        name = (f"{time.strftime('%Y%m%d-%H%M%S')}_"
                f"{'heron' if is_heron else 'other'}_{score:.2f}_"
                f"{event_id.replace('/', '_')}.jpg")
        (self.save_dir / name).write_bytes(jpg)
        files = sorted(self.save_dir.glob("*.jpg"), key=os.path.getmtime)
        for old in files[:-self.save_max]:
            old.unlink(missing_ok=True)


def load_verifier(cfg: dict):
    if cfg["verifier"] == "none":
        return None
    try:
        return ClipVerifier(cfg["frigate_url"], cfg["clip_model"],
                            cfg["clip_threshold"], cfg["save_crops_dir"],
                            cfg["save_crops_max"],
                            live_frame=not cfg["snapshot_only"],
                            crop_pad=cfg["crop_pad"])
    except ImportError:
        log.warning("CLIP libraries not installed; relying on Frigate's "
                    "bird classification (sub_label) only")
        return None
