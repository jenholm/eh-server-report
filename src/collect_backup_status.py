from datetime import datetime, timezone

from src.models import BackupInfo
from src.ssh_utils import get_ssh_client


def _parse_marker_path(path: str) -> tuple[str | None, str | None, str]:
    """Returns (host, server_name, local_path) from a marker path.
    Handles UNC paths like \\\\SERVER\\share\\path and local paths."""
    if path.startswith("\\\\"):
        parts = path.split("\\")
        host = parts[2]
        local_path = "\\".join(parts[3:])
        return host, host, local_path
    return None, None, path


def _read_marker_ssh(host: str, server_name: str, file_path: str,
                     username: str = "jenholm",
                     password: str | None = None,
                     key_path: str | None = None) -> datetime | None:
    client = get_ssh_client(host, username, password=password, key_path=key_path)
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


def collect_backup_status(backup_configs: list[dict], thresholds: dict,
                          servers_config: list[dict] | None = None) -> list[BackupInfo]:
    # Build lookup maps from server configs
    server_addr_lookup: dict[str, str] = {}
    server_auth_lookup: dict[str, dict] = {}
    if servers_config:
        for sc in servers_config:
            name = sc.get("name", "")
            server_addr_lookup[name] = sc.get("address", name)
            server_auth_lookup[name] = {
                "ssh_user": sc.get("ssh_user", "jenholm"),
                "ssh_password": sc.get("ssh_password"),
                "ssh_key_path": sc.get("ssh_key_path"),
            }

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
                ssh_addr = server_addr_lookup.get(host, host)
                marker_user = cfg.get("marker_user") or server_auth_lookup.get(host, {}).get("ssh_user", "jenholm")
                marker_password = cfg.get("marker_password") or server_auth_lookup.get(host, {}).get("ssh_password")
                marker_key_path = cfg.get("marker_key_path") or server_auth_lookup.get(host, {}).get("ssh_key_path")
                last_time = _read_marker_ssh(ssh_addr, server_name, local_path,
                                             username=marker_user, password=marker_password, key_path=marker_key_path)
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
