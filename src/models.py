from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class DiskInfo:
    volume: str
    label: str = ""
    size_gb: float = 0.0
    free_gb: float = 0.0
    used_percent: float = 0.0
    status: str = "green"
    filesystem: str = ""


@dataclass
class BackupInfo:
    name: str
    source_server: str
    source_path: str
    last_success: Optional[datetime] = None
    age_hours: Optional[float] = None
    status: str = "unknown"
    status_text: str = "Unknown"
    expected_frequency_hours: int = 24


@dataclass
class AlertInfo:
    source: str
    severity: str
    message: str
    timestamp: Optional[datetime] = None
    server: str = ""


@dataclass
class ServerStatus:
    name: str
    address: str
    os_family: str = ""
    status: str = "unknown"
    status_text: str = "Unknown"
    collector_status: str = "pending"
    os_name: str = ""
    os_version: str = ""
    cpu: str = ""
    ram_total_gb: float = 0.0
    disks: list[DiskInfo] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    recent_changes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    os_hint: str = ""
    cpu_hint: str = ""
    ram_hint_gb: float = 0.0
    role: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class StatusReport:
    generated_at: datetime = field(default_factory=datetime.now)
    servers: list[ServerStatus] = field(default_factory=list)
    backups: list[BackupInfo] = field(default_factory=list)
    alerts: list[AlertInfo] = field(default_factory=list)
    summary_green: int = 0
    summary_yellow: int = 0
    summary_red: int = 0
    overall_status: str = "green"

    def to_dict(self):
        return {
            "generated_at": self.generated_at.isoformat(),
            "overall_status": self.overall_status,
            "summary_green": self.summary_green,
            "summary_yellow": self.summary_yellow,
            "summary_red": self.summary_red,
            "servers": [s.to_dict() for s in self.servers],
            "backups": [asdict(b) for b in self.backups],
            "alerts": [asdict(a) for a in self.alerts],
        }
