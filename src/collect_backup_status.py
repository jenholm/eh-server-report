import os
from datetime import datetime, timezone
from pathlib import Path

import paramiko
from dotenv import load_dotenv

from src.models import BackupInfo

_SSH_CLIENTS: dict[str, paramiko.SSHClient] = {}
_SSH_PASSWORD: str | None = None


def _get_ssh_password() -> str | None:
    global _SSH_PASSWORD
    if _SSH_PASSWORD is not None:
        return _SSH_PASSWORD
    env_path = Path(__file__).parent.parent / "config" / "email.env"
    load_dotenv(env_path)
    _SSH_PASSWORD = os.getenv("SMTP_PASSWORD")
    return _SSH_PASSWORD


def _get_ssh_client(host: str, username: str, timeout: int = 10) -> paramiko.SSHClient | None:
    cache_key = f"{username}@{host}"
    if cache_key in _SSH_CLIENTS:
        try:
            transport = _SSH_CLIENTS[cache_key].get_transport()
            if transport and transport.is_active():
                return _SSH_CLIENTS[cache_key]
        except Exception:
            pass
        del _SSH_CLIENTS[cache_key]

    password = _get_ssh_password()
    if not password:
        return None

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(host, username=username, password=password, timeout=timeout)
        _SSH_CLIENTS[cache_key] = client
        return client
    except Exception:
        try:
            client.close()
        except Exception:
            pass
        return None


def _parse_marker_path(path: str) -> tuple[str | None, str | None, str]:
    """Returns (host, server_name, local_path) from a marker path.
    Handles UNC paths like \\\\SERVER\\share\\path and local paths."""
    if path.startswith("\\\\"):
        parts = path.split("\\")
        host = parts[2]
        local_path = "\\".join(parts[3:])
        return host, host, local_path
    return None, None, path


def _read_marker_ssh(host: str, server_name: str, file_path: str, username: str = "jenholm") -> datetime | None:
    client = _get_ssh_client(host, username)
    if client is None:
        return None
    try:
        cmd = f'powershell -Command "Get-Content \'{file_path}\' -ErrorAction SilentlyContinue"'
        stdin, stdout, stderr = client.exec_command(cmd)
        content = stdout.read().decode("utf-8", errors="replace").strip()
        if not content:
            return None
        return _parse_timestamp(content)
    except Exception:
        return None


def _read_marker_local(path: str) -> datetime | None:
    try:
        with open(path, "r") as f:
            content = f.read().strip()
        return _parse_timestamp(content)
    except (FileNotFoundError, PermissionError, OSError):
        return None


def _parse_timestamp(content: str) -> datetime | None:
    for line in content.split("\n"):
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 2)
        if len(parts) >= 2:
            date_str = f"{parts[0]} {parts[1]}"
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S"):
                try:
                    return datetime.strptime(date_str, fmt).replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
    return None


def collect_backup_status(backup_configs: list[dict], thresholds: dict, server_lookup: dict[str, str] | None = None) -> list[BackupInfo]:
    backup_thresholds = thresholds.get("backup", {})
    green_max = backup_thresholds.get("green_max_age_hours", 26)
    yellow_max = backup_thresholds.get("yellow_max_age_hours", 72)
    red_min = backup_thresholds.get("red_min_age_hours", 72)

    results = []
    now = datetime.now(timezone.utc)

    for cfg in backup_configs:
        info = BackupInfo(
            name=cfg.get("name", "Unnamed"),
            source_server=cfg.get("source_server", ""),
            source_path=cfg.get("source_path", ""),
            expected_frequency_hours=cfg.get("expected_frequency_hours", 24),
        )

        method = cfg.get("method", "")
        marker_path = cfg.get("marker_file", "")

        if method == "marker_file" and marker_path:
            host, server_name, local_path = _parse_marker_path(marker_path)
            if host:
                # Resolve server name to IP if possible (for SSH)
                ssh_addr = host
                if server_lookup:
                    ssh_addr = server_lookup.get(host, host)
                marker_user = cfg.get("marker_user", "jenholm")
                last_time = _read_marker_ssh(ssh_addr, server_name, local_path, marker_user)
            else:
                last_time = _read_marker_local(marker_path)

            if last_time:
                info.last_success = last_time
                age = (now - last_time).total_seconds() / 3600
                info.age_hours = round(age, 1)
                if age <= green_max:
                    info.status = "green"
                    info.status_text = "OK"
                elif age <= yellow_max:
                    info.status = "yellow"
                    info.status_text = "Stale"
                else:
                    info.status = "red"
                    info.status_text = "Overdue"
            else:
                info.status = "red"
                info.status_text = "Unknown / No Marker"
        else:
            info.status = "yellow"
            info.status_text = "Method Not Configured"

        results.append(info)

    return results
