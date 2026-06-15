import base64
import json
import os
import subprocess
from pathlib import Path

import paramiko
from dotenv import load_dotenv

from src.models import DiskInfo, ServerStatus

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


def _run_ssh(host: str, command: str, timeout: int = 10, username: str = "jenholm") -> str | None:
    client = _get_ssh_client(host, username, timeout)
    if client is None:
        return None
    try:
        encoded = base64.b64encode(command.encode("utf-16le")).decode()
        cmd = f"powershell -EncodedCommand {encoded}"
        stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode("utf-8", errors="replace").strip()
        return output
    except Exception:
        return None


def _ping_host(host: str, count: int = 1, timeout: int = 3) -> bool:
    try:
        result = subprocess.run(
            ["ping", "-c", str(count), "-W", str(timeout), host],
            capture_output=True, text=True, timeout=timeout + 2
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


_POWERSHELL_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$result = [PSCustomObject]@{
    hostname = $env:COMPUTERNAME
    os_name = (Get-CimInstance Win32_OperatingSystem).Caption
    os_version = (Get-CimInstance Win32_OperatingSystem).Version
    cpu = (Get-CimInstance Win32_Processor).Name
    ram_total_gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
    volumes = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
        [PSCustomObject]@{
            name = $_.DeviceID
            label = $_.VolumeName
            size_gb = [math]::Round($_.Size / 1GB, 1)
            free_gb = [math]::Round($_.FreeSpace / 1GB, 1)
            used_percent = [math]::Round((($_.Size - $_.FreeSpace) / $_.Size) * 100, 1)
        }
    })
    hotfixes = @(Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 10 -ErrorAction SilentlyContinue | ForEach-Object {
        [PSCustomObject]@{
            hotfix_id = $_.HotFixID
            installed_on = $_.InstalledOn.ToString()
            description = $_.Description
        }
    })
    alerts = @(Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2,3; StartTime=(Get-Date).AddDays(-1)} -MaxEvents 20 -ErrorAction SilentlyContinue | ForEach-Object {
        [PSCustomObject]@{
            time = $_.TimeCreated.ToString()
            provider = $_.ProviderName
            id = $_.Id
            level = $_.LevelDisplayName
            message = $_.Message.Substring(0, [math]::Min(300, $_.Message.Length))
        }
    })
}
$result | ConvertTo-Json -Depth 6
"""


def _parse_windows_json(raw: str) -> dict | None:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def collect_windows_server(server_config: dict, thresholds: dict) -> ServerStatus:
    host = server_config["address"]
    name = server_config["name"]
    ssh_timeout = thresholds.get("ssh", {}).get("timeout_seconds", 10)
    ping_timeout = thresholds.get("ping", {}).get("timeout_seconds", 3)
    ping_count = thresholds.get("ping", {}).get("count", 1)

    disk_thresholds = thresholds.get("disk", {})
    green_max = disk_thresholds.get("green_max_used_percent", 75)
    yellow_max = disk_thresholds.get("yellow_max_used_percent", 90)

    status = ServerStatus(
        name=name,
        address=host,
        os_family="windows",
        os_hint=server_config.get("os_version_hint", ""),
        cpu_hint=server_config.get("cpu_hint", ""),
        ram_hint_gb=server_config.get("ram_hint_gb", 0),
        role=server_config.get("role", ""),
    )

    ping_ok = _ping_host(host, count=ping_count, timeout=ping_timeout)
    if not ping_ok:
        status.status = "red"
        status.status_text = "Down"
        status.collector_status = "ping_failed"
        status.errors.append("Ping failed")
        return status

    ssh_enabled = server_config.get("ssh_enabled", False)
    winrm_enabled = server_config.get("winrm_enabled", False)
    ssh_user = server_config.get("ssh_user", "jenholm")

    collected = False

    if ssh_enabled:
        raw = _run_ssh(host, _POWERSHELL_SCRIPT, ssh_timeout, username=ssh_user)
        if raw:
            data = _parse_windows_json(raw)
            if data:
                _apply_windows_data(status, data, green_max, yellow_max)
                collected = True

    if not collected and winrm_enabled:
        status.collector_status = "winrm_attempted"
        status.errors.append("WinRM collection not yet implemented; SSH unavailable")
        status.status = "yellow"
        status.status_text = "Problems"

    if not collected:
        if ssh_enabled:
            status.collector_status = "ssh_failed"
            status.errors.append("SSH collector failed")
        elif not winrm_enabled:
            status.collector_status = "collector_unavailable"
            status.errors.append("No collector method available (SSH disabled, WinRM disabled)")

        if not status.errors:
            status.collector_status = "collector_unavailable"
            status.errors.append("Collector unavailable")

        status.status = "yellow"
        status.status_text = "Problems"

    if collected:
        status.collector_status = "ok"
        has_issues = bool(status.alerts) or any(
            d.status != "green" for d in status.disks
        )
        if has_issues:
            status.status = "yellow"
            status.status_text = "Problems"
        else:
            status.status = "green"
            status.status_text = "Up"

    return status


def _apply_windows_data(
    status: ServerStatus, data: dict, green_max: float, yellow_max: float
) -> None:
    status.os_name = data.get("os_name") or ""
    status.os_version = data.get("os_version") or ""
    status.cpu = data.get("cpu") or ""
    status.ram_total_gb = data.get("ram_total_gb") or 0.0

    volumes = data.get("volumes") or []
    for vol in volumes:
        used_pct = vol.get("used_percent", 0)
        if used_pct > yellow_max:
            disk_status = "red"
        elif used_pct > green_max:
            disk_status = "yellow"
        else:
            disk_status = "green"
        status.disks.append(DiskInfo(
            volume=vol.get("name", ""),
            label=vol.get("label", ""),
            size_gb=vol.get("size_gb", 0),
            free_gb=vol.get("free_gb", 0),
            used_percent=used_pct,
            status=disk_status,
        ))

    hotfixes = data.get("hotfixes") or []
    for hf in hotfixes:
        installed = hf.get("installed_on", "")
        desc = hf.get("description", "")
        hf_id = hf.get("hotfix_id", "")
        status.recent_changes.append(f"Hotfix {hf_id}: {desc} ({installed})")

    alerts = data.get("alerts") or []
    for alert in alerts:
        msg = alert.get("message", "")
        level = alert.get("level", "")
        provider = alert.get("provider", "")
        time = alert.get("time", "")
        status.alerts.append(f"[{level}] {provider}: {msg[:200]} ({time})")
