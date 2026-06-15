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
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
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


def _parse_df_output(df_output: str) -> list[DiskInfo]:
    disks = []
    for line in df_output.strip().split("\n"):
        parts = line.split()
        if len(parts) < 7:
            continue
        if parts[1] in ("tmpfs", "devtmpfs", "overlay", "squashfs", "efivarfs"):
            continue
        fstype = parts[1]
        mountpoint = parts[6]
        try:
            size = int(parts[2])
            used = int(parts[3])
            free = int(parts[4])
        except (ValueError, IndexError):
            continue
        if size == 0:
            continue
        used_percent = round((used / size) * 100, 1)
        disks.append(DiskInfo(
            volume=mountpoint,
            label="",
            size_gb=round(size / (1024**3), 1),
            free_gb=round(free / (1024**3), 1),
            used_percent=used_percent,
            filesystem=fstype,
        ))
    return disks


def _parse_os_release(os_output: str) -> tuple[str, str]:
    name = ""
    version = ""
    for line in os_output.strip().split("\n"):
        if line.startswith("PRETTY_NAME="):
            name = line.split("=", 1)[1].strip('"')
        elif line.startswith("VERSION_ID="):
            version = line.split("=", 1)[1].strip('"')
    return name, version


def _parse_lscpu(cpu_output: str) -> str:
    for line in cpu_output.strip().split("\n"):
        if "Model name" in line:
            return line.split(":", 1)[1].strip()
    return ""


def _parse_free_mem(free_output: str) -> float:
    for line in free_output.strip().split("\n"):
        if line.startswith("Mem:"):
            parts = line.split()
            try:
                total_bytes = int(parts[1])
                return round(total_bytes / (1024**3), 1)
            except (ValueError, IndexError):
                break
    return 0.0


def _parse_failed_services(output: str) -> list[str]:
    services = []
    for line in output.strip().split("\n"):
        line = line.strip()
        if not line or line.startswith("UNIT") or line.startswith("Legend"):
            continue
        if line.startswith("\u25cf") or "loaded failed failed" in line:
            parts = line.split()
            if parts:
                services.append(line)
    return services


def _parse_journal_alerts(output: str) -> list[str]:
    lines = [l.strip() for l in output.strip().split("\n") if l.strip()]
    lines = [l for l in lines if "-- No entries --" not in l]
    return lines[:30]


def _parse_dpkg_log(output: str) -> list[str]:
    lines = [l.strip() for l in output.strip().split("\n") if l.strip()]
    return lines[-15:]


def _parse_upgradable(output: str) -> list[str]:
    packages = []
    for line in output.strip().split("\n"):
        if "/" in line and "upgradable" in line:
            pkg = line.split("/")[0]
            packages.append(f"{pkg} can be upgraded")
    return packages[:20]


def collect_linux_server(server_config: dict, thresholds: dict) -> ServerStatus:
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
        os_family="linux",
        os_hint=server_config.get("distro_hint", ""),
        cpu_hint=server_config.get("cpu_hint", ""),
        ram_hint_gb=server_config.get("ram_hint_gb", 0),
        role=server_config.get("role", ""),
    )

    ssh_user = server_config.get("ssh_user", "jenholm")

    ping_ok = _ping_host(host, count=ping_count, timeout=ping_timeout)
    if not ping_ok:
        status.status = "red"
        status.status_text = "Down"
        status.collector_status = "ping_failed"
        status.errors.append("Ping failed")
        return status

    if not server_config.get("ssh_enabled", False):
        status.status = "yellow"
        status.status_text = "Problems"
        status.collector_status = "ssh_disabled"
        status.errors.append("SSH not enabled in config")
        return status

    os_output = _run_ssh(host, "cat /etc/os-release", ssh_timeout, username=ssh_user)
    if os_output is None:
        status.errors.append("SSH connection failed")
        status.status = "yellow"
        status.status_text = "Problems"
        status.collector_status = "ssh_failed"
        return status

    status.os_name, status.os_version = _parse_os_release(os_output)

    cpu_output = _run_ssh(host, "lscpu", ssh_timeout, username=ssh_user)
    if cpu_output:
        status.cpu = _parse_lscpu(cpu_output)

    free_output = _run_ssh(host, "free -b", ssh_timeout, username=ssh_user)
    if free_output:
        status.ram_total_gb = _parse_free_mem(free_output)

    df_output = _run_ssh(host, "df -B1 -T", ssh_timeout, username=ssh_user)
    if df_output:
        disks = _parse_df_output(df_output)
        for disk in disks:
            if disk.used_percent > yellow_max:
                disk.status = "red"
            elif disk.used_percent > green_max:
                disk.status = "yellow"
        status.disks = disks
    else:
        status.collector_status = "disk_query_failed"
        status.errors.append("Disk query failed")
        status.status = "yellow"
        status.status_text = "Problems"

    failed = _run_ssh(host, "systemctl --failed --no-pager 2>/dev/null", ssh_timeout, username=ssh_user)
    if failed:
        failed_services = _parse_failed_services(failed)
        if failed_services:
            status.alerts.extend(f"Failed service: {s}" for s in failed_services)

    jctl = _run_ssh(host,
                    'journalctl -p warning..alert --since "24 hours ago" --no-pager 2>/dev/null',
                    ssh_timeout, username=ssh_user)
    if jctl:
        journal_alerts = _parse_journal_alerts(jctl)
        if journal_alerts:
            status.alerts.extend(f"Journal: {a}" for a in journal_alerts[-10:])

    dpkg_install = _run_ssh(host, 'grep " install " /var/log/dpkg.log 2>/dev/null | tail -20',
                            ssh_timeout, username=ssh_user)
    if dpkg_install:
        for line in _parse_dpkg_log(dpkg_install):
            status.recent_changes.append(f"Installed: {line}")

    dpkg_upgrade = _run_ssh(host, 'grep " upgrade " /var/log/dpkg.log 2>/dev/null | tail -20',
                            ssh_timeout, username=ssh_user)
    if dpkg_upgrade:
        for line in _parse_dpkg_log(dpkg_upgrade):
            status.recent_changes.append(f"Upgraded: {line}")

    upgradable = _run_ssh(host, "apt list --upgradable 2>/dev/null", ssh_timeout, username=ssh_user)
    if upgradable:
        pkgs = _parse_upgradable(upgradable)
        if pkgs:
            for p in pkgs:
                status.recent_changes.append(p)

    if not status.errors:
        has_issues = bool(status.alerts) or any(
            d.status != "green" for d in status.disks
        )
        if has_issues:
            status.status = "yellow"
            status.status_text = "Problems"
        else:
            status.status = "green"
            status.status_text = "Up"

    status.collector_status = "ok"
    return status
