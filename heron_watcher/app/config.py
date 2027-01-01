"""Settings come from /data/options.json (HA add-on), a JSON file named by
HERON_CONFIG, and HERON_<KEY> environment variables, in that order."""
from __future__ import annotations

import json
import logging
import os

import requests

log = logging.getLogger(__name__)

DEFAULTS = {
    "frigate_url": "http://ccab4aaf-frigate:5000",
    "frigate_topic_prefix": "frigate",
    "mqtt_host": "",
    "mqtt_port": 1883,
    "mqtt_username": "",
    "mqtt_password": "",
    "topic_prefix": "heron_scarer",
    "cameras": [],
    "labels": ["bird"],
    "zones": [],
    "min_score": 0.6,
    "min_area": 1500,
    "min_dwell_s": 2.0,
    "heron_pattern": "heron|ardea|egret|bittern",
    "sub_label_min_score": 0.5,
    "trust_sub_label": False,
    "verifier": "clip",            # clip | none
    "clip_model": "openai/clip-vit-base-patch32",
    "clip_threshold": 0.6,
    "verify_interval_s": 4.0,
    "max_verifications": 5,
    "verify_confirmations": 2,
    "carry_streak_s": 30.0,
    "snapshot_only": False,
    "crop_pad": 0.3,
    "retrigger_s": 60.0,
    "accept_unverified": False,
    "save_crops_dir": "/share/heron_scarer/crops",
    "save_crops_max": 500,
    "log_level": "INFO",
}


def _coerce(raw: str, like):
    if isinstance(like, bool):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(like, int):
        return int(raw)
    if isinstance(like, float):
        return float(raw)
    if isinstance(like, list):
        return [x.strip() for x in raw.split(",") if x.strip()]
    return raw


def _supervisor_mqtt() -> dict:
    """Inside an HA add-on, ask the Supervisor for the MQTT broker details."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return {}
    try:
        r = requests.get("http://supervisor/services/mqtt", timeout=5,
                         headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        d = r.json()["data"]
        return {"mqtt_host": d["host"], "mqtt_port": int(d["port"]),
                "mqtt_username": d.get("username", ""),
                "mqtt_password": d.get("password", "")}
    except Exception as e:  # noqa: BLE001
        log.warning("Could not get MQTT details from Supervisor: %s", e)
        return {}


def load() -> dict:
    cfg = dict(DEFAULTS)
    path = os.environ.get("HERON_CONFIG", "/data/options.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items()
                        if v not in (None, "")})
    for key, default in DEFAULTS.items():
        raw = os.environ.get("HERON_" + key.upper())
        if raw is not None:
            cfg[key] = _coerce(raw, default)
    if not cfg["mqtt_host"]:
        cfg.update(_supervisor_mqtt())
    if not cfg["mqtt_host"]:
        cfg["mqtt_host"] = "core-mosquitto"
    return cfg
