import base64
import select
import socket
from datetime import datetime, timezone

from src.models import BackupInfo
from src.ssh_utils import get_ssh_client


def _get_latest_dir_mtime(host: str, source_path: str, os_family: str,
                          username: str = "jenholm",
                          password: str | None = None,
                          key_path: str | None = None,
                          timeout: int = 10) -> datetime | None:
    client = get_ssh_client(host, username, password=password, key_path=key_path,
                            timeout=timeout)
    if client is None:
        return None
    try:
        if os_family == "linux":
            cmd = (
                f"find '{source_path}' -type f -printf '%T@\\n' 2>/dev/null "
                f"| sort -rn | head -1 "
                f"| while read ts; do date -d \"@$ts\" '+%Y-%m-%d %H:%M:%S'; done"
            )
            stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        else:
            ps_cmd = (
                f"$max=[datetime]::MinValue;"
                f"Get-ChildItem '{source_path}' -Recurse -File -ErrorAction SilentlyContinue "
                f"| ForEach-Object {{ if ($_.LastWriteTime -gt $max) "
                f"{{ $max = $_.LastWriteTime }} }};"
                f"if ($max -gt [datetime]::MinValue) "
                f"{{ $max.ToString('yyyy-MM-dd HH:mm:ss') }} else {{ '' }}"
            )
            encoded = base64.b64encode(ps_cmd.encode("utf-16le")).decode()
            cmd = f"powershell -EncodedCommand {encoded}"
            stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)

        stdout.channel.settimeout(timeout)
        chan = stdout.channel
        output = b""
        deadline = timeout
        while True:
            r, w, e = select.select([chan], [], [], deadline)
            if not r:
                break
            data = chan.recv(4096)
            if not data:
                break
            output += data
        content = output.decode("utf-8", errors="replace").strip()
        if not content:
            return None
        return _parse_timestamp(content)
    except Exception:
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
    server_addr_lookup: dict[str, str] = {}
    server_auth_lookup: dict[str, dict] = {}
    server_os_lookup: dict[str, str] = {}
    if servers_config:
        for sc in servers_config:
            name = sc.get("name", "")
            server_addr_lookup[name] = sc.get("address", name)
            server_auth_lookup[name] = {
                "ssh_user": sc.get("ssh_user", "jenholm"),
                "ssh_password": sc.get("ssh_password"),
                "ssh_key_path": sc.get("ssh_key_path"),
            }
            server_os_lookup[name] = sc.get("os_family", "windows")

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

        source_server = cfg.get("source_server", "")
        source_path = cfg.get("source_path", "")

        if source_server and source_path:
            ssh_addr = server_addr_lookup.get(source_server, source_server)
            os_family = server_os_lookup.get(source_server, "windows")
            auth = server_auth_lookup.get(source_server, {})

            last_time = _get_latest_dir_mtime(
                ssh_addr, source_path, os_family,
                username=auth.get("ssh_user", "jenholm"),
                password=auth.get("ssh_password"),
                key_path=auth.get("ssh_key_path"),
            )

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
                info.status_text = "Unable to check directory"
        else:
            info.status = "yellow"
            info.status_text = "Source not configured"

        results.append(info)

    return results
