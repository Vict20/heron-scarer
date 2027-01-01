"""Heron watcher: Frigate MQTT events in, heron triggers out to Home Assistant.

Topics published (prefix = topic_prefix, default "heron_scarer"):
  <prefix>/status    online/offline (retained, availability)
  <prefix>/present   ON/OFF while a confirmed heron is in view (retained)
  <prefix>/trigger   JSON per trigger: fire the deterrent on this
  <prefix>/last      JSON of the last trigger (retained, sensor attributes)
"""
from __future__ import annotations

import json
import logging
import queue
import signal
import threading
import time
from dataclasses import asdict, fields

import paho.mqtt.client as mqtt

from . import config
from .logic import Presence, Settings, Tracker, Trigger, Verify
from .verifier import load_verifier

log = logging.getLogger("heron_watcher")


class Service:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.prefix = cfg["topic_prefix"]
        self.verifier = load_verifier(cfg)
        names = {f.name for f in fields(Settings)}
        self.tracker = Tracker(Settings(**{k: v for k, v in cfg.items()
                                           if k in names}),
                               has_verifier=self.verifier is not None)
        self.lock = threading.Lock()
        self.jobs: queue.Queue[Verify] = queue.Queue()

        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                client_id="heron_watcher")
        if cfg["mqtt_username"]:
            self.mqtt.username_pw_set(cfg["mqtt_username"],
                                      cfg["mqtt_password"])
        self.mqtt.will_set(f"{self.prefix}/status", "offline", retain=True)
        self.mqtt.on_connect = self._on_connect
        self.mqtt.on_message = self._on_message

    # -- MQTT --------------------------------------------------------------
    def _on_connect(self, client, _userdata, _flags, reason, _props):
        log.info("Connected to MQTT (%s)", reason)
        client.subscribe(f"{self.cfg['frigate_topic_prefix']}/events")
        self._publish_discovery()
        client.publish(f"{self.prefix}/status", "online", retain=True)
        client.publish(f"{self.prefix}/present",
                       "ON" if self.tracker.present else "OFF", retain=True)

    def _on_message(self, _client, _userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        with self.lock:
            actions = self.tracker.handle(data)
        self._run(actions)

    def _publish_discovery(self):
        device = {"identifiers": ["heron_scarer"], "name": "Heron Scarer",
                  "manufacturer": "DIY", "model": "heron_watcher"}
        avail = {"availability_topic": f"{self.prefix}/status"}
        entities = {
            "binary_sensor/heron_scarer/present": {
                "name": "Heron present", "unique_id": "heron_scarer_present",
                "state_topic": f"{self.prefix}/present", "icon": "mdi:bird",
                "device_class": "occupancy",
            },
            "sensor/heron_scarer/last": {
                "name": "Last heron", "unique_id": "heron_scarer_last",
                "state_topic": f"{self.prefix}/last",
                "value_template": "{{ value_json.time }}",
                "json_attributes_topic": f"{self.prefix}/last",
                "device_class": "timestamp", "icon": "mdi:bird",
            },
        }
        for path, conf in entities.items():
            conf.update(avail, device=device)
            self.mqtt.publish(f"homeassistant/{path}/config",
                              json.dumps(conf), retain=True)

    # -- actions -----------------------------------------------------------
    def _run(self, actions):
        for a in actions:
            if isinstance(a, Verify):
                self.jobs.put(a)
            elif isinstance(a, Trigger):
                payload = asdict(a) | {
                    "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
                log.warning("HERON on %s (%s, %.2f) - triggering",
                            a.camera, a.reason, a.confidence)
                body = json.dumps(payload)
                self.mqtt.publish(f"{self.prefix}/trigger", body)
                self.mqtt.publish(f"{self.prefix}/last", body, retain=True)
            elif isinstance(a, Presence):
                self.mqtt.publish(f"{self.prefix}/present",
                                  "ON" if a.present else "OFF", retain=True)

    def _verify_worker(self):
        while True:
            job = self.jobs.get()
            try:
                ok, score, label = self.verifier.verify(job)
            except Exception as e:  # noqa: BLE001
                log.warning("Verify failed for %s: %s", job.event_id, e)
                ok, score, label = False, 0.0, "error"
            with self.lock:
                actions = self.tracker.verified(job.event_id, ok, score, label)
            self._run(actions)

    def _ticker(self):
        while True:
            time.sleep(1)
            with self.lock:
                actions = self.tracker.tick()
            self._run(actions)

    def _stop(self, signum, _frame):
        """HA stops the add-on with SIGTERM: say offline, then leave cleanly."""
        log.info("Stopping (signal %s)", signum)
        self.mqtt.publish(f"{self.prefix}/status", "offline", retain=True)
        self.mqtt.disconnect()

    def run(self):
        signal.signal(signal.SIGTERM, self._stop)
        if self.verifier:
            threading.Thread(target=self._verify_worker, daemon=True).start()
        threading.Thread(target=self._ticker, daemon=True).start()
        log.info("Connecting to MQTT %s:%s", self.cfg["mqtt_host"],
                 self.cfg["mqtt_port"])
        self.mqtt.connect_async(self.cfg["mqtt_host"], self.cfg["mqtt_port"])
        self.mqtt.loop_forever(retry_first_connection=True)


def main():
    cfg = config.load()
    logging.basicConfig(level=cfg["log_level"],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    Service(cfg).run()


if __name__ == "__main__":
    main()
