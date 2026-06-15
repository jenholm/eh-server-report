import json
import os
from datetime import datetime
from src.models import AlertInfo


MANUAL_EVENTS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "data", "logs", "manual_events.jsonl"
)


def load_manual_events() -> list[AlertInfo]:
    alerts = []
    if not os.path.exists(MANUAL_EVENTS_PATH):
        return alerts
    try:
        with open(MANUAL_EVENTS_PATH, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                    alerts.append(AlertInfo(
                        source="manual",
                        server=event.get("server", ""),
                        severity=event.get("type", "info"),
                        message=event.get("message", ""),
                        timestamp=datetime.fromisoformat(event["datetime"])
                        if event.get("datetime") else None,
                    ))
                except (json.JSONDecodeError, KeyError, ValueError):
                    continue
    except OSError:
        pass
    return alerts
