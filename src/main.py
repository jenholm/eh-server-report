#!/usr/bin/env python3
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml

from src.collect_linux import collect_linux_server
from src.collect_windows import collect_windows_server
from src.collect_backup_status import collect_backup_status
from src.collect_alerts import load_manual_events
from src.models import StatusReport
from src.render_email import render_report, generate_subject
from src.send_email import send_email, load_email_config

BASE_DIR = os.path.dirname(os.path.dirname(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
DATA_DIR = os.path.join(BASE_DIR, "data")
HISTORY_DIR = os.path.join(DATA_DIR, "history")


def load_yaml(filename: str) -> dict:
    path = os.path.join(CONFIG_DIR, filename)
    with open(path, "r") as f:
        return yaml.safe_load(f)


def build_mock_report() -> StatusReport:
    from src.models import ServerStatus, DiskInfo, BackupInfo, AlertInfo
    from datetime import datetime, timezone, timedelta

    report = StatusReport()
    report.generated_at = datetime.now()

    mock_servers = [
        ServerStatus(
            name="frankensteinmint", address="192.168.1.112", os_family="linux",
            status="green", status_text="Up", collector_status="ok",
            os_name="Linux Mint 22", os_version="22",
            cpu="Intel XEON E3-1246", ram_total_gb=16,
            disks=[
                DiskInfo(volume="/", label="root", size_gb=238, free_gb=120,
                         used_percent=49.6, status="green"),
                DiskInfo(volume="/home", label="home", size_gb=900, free_gb=400,
                         used_percent=55.6, status="green"),
                DiskInfo(volume="/var", label="var", size_gb=100, free_gb=15,
                         used_percent=85.0, status="yellow"),
            ],
        ),
        ServerStatus(
            name="YOUNG-FRANKENSTEIN", address="192.168.1.136", os_family="windows",
            status="green", status_text="Up", collector_status="ok",
            os_name="Windows Server 2022 Standard", os_version="10.0.20348",
            cpu="Xeon E-224G", ram_total_gb=24,
            disks=[
                DiskInfo(volume="C:", label="OS", size_gb=500, free_gb=220,
                         used_percent=56.0, status="green"),
                DiskInfo(volume="D:", label="Data", size_gb=2000, free_gb=800,
                         used_percent=60.0, status="green"),
                DiskInfo(volume="E:", label="Backups", size_gb=4000, free_gb=500,
                         used_percent=87.5, status="yellow"),
            ],
        ),
        ServerStatus(
            name="MONSTER", address="192.168.1.164", os_family="windows",
            status="yellow", status_text="Problems", collector_status="ssh_disabled",
            os_name="", os_version="",
            cpu="", ram_total_gb=0,
            os_hint="Windows Server 2012 R2", cpu_hint="Intel XEON E31275", ram_hint_gb=16,
            errors=["Collector unavailable: SSH/WinRM not configured"],
            disks=[],
        ),
        ServerStatus(
            name="cellardwellar", address="192.168.1.140", os_family="windows",
            status="red", status_text="Down", collector_status="ping_failed",
            os_name="", os_version="",
            cpu="", ram_total_gb=0,
            os_hint="Windows Server 2012 R2", cpu_hint="Intel XEON E3-1225", ram_hint_gb=16,
            errors=["Ping failed"],
            disks=[],
        ),
        ServerStatus(
            name="Dr-Frankenserver", address="192.168.1.217", os_family="windows",
            status="green", status_text="Up", collector_status="ok",
            os_name="Windows Server 2022 Standard", os_version="10.0.20348",
            cpu="i3-4130", ram_total_gb=16,
            disks=[
                DiskInfo(volume="C:", label="OS", size_gb=240, free_gb=90,
                         used_percent=62.5, status="green"),
                DiskInfo(volume="D:", label="Storage", size_gb=2000, free_gb=1500,
                         used_percent=25.0, status="green"),
            ],
        ),
        ServerStatus(
            name="108", address="192.168.1.108", os_family="linux",
            status="yellow", status_text="Problems", collector_status="ok",
            os_name="Linux Mint 22", os_version="22",
            cpu="Intel Core i5-6500", ram_total_gb=16,
            disks=[
                DiskInfo(volume="/", label="root", size_gb=238, free_gb=10,
                         used_percent=95.8, status="red"),
            ],
            alerts=["Disk / at 95.8% used"],
        ),
    ]

    report.servers = mock_servers
    report.backups = [
        BackupInfo(
            name="The Eternity Walker",
            source_server="YOUNG-FRANKENSTEIN",
            source_path="C:\\Enholm\\writing\\The Eternity Walker\\",
            last_success=datetime.now(timezone.utc) - timedelta(hours=2),
            age_hours=2, status="green", status_text="OK",
        ),
        BackupInfo(
            name="Obsidian Vaults",
            source_server="YOUNG-FRANKENSTEIN",
            source_path="C:\\Users\\Administrator\\obsidian_vaults\\",
            last_success=datetime.now(timezone.utc) - timedelta(hours=72),
            age_hours=72, status="red", status_text="Overdue",
        ),
    ]
    report.alerts = [
        AlertInfo(
            source="manual", server="YOUNG-FRANKENSTEIN",
            severity="upgrade",
            message="Installed Python 3.12 and updated backup script",
            timestamp=datetime.now(),
        ),
    ]

    _compute_summary(report)
    return report


def _compute_summary(report: StatusReport) -> None:
    green = yellow = red = 0
    for s in report.servers:
        if s.status == "green":
            green += 1
        elif s.status == "red":
            red += 1
        else:
            yellow += 1
    report.summary_green = green
    report.summary_yellow = yellow
    report.summary_red = red
    if red > 0:
        report.overall_status = "red"
    elif yellow > 0:
        report.overall_status = "yellow"
    else:
        report.overall_status = "green"


def collect_all(servers_config: list[dict], thresholds: dict) -> list:
    results = []
    for sc in servers_config:
        if sc.get("enabled", True) is False:
            continue
        os_family = sc.get("os_family", "linux")
        try:
            if os_family == "linux":
                status = collect_linux_server(sc, thresholds)
            else:
                status = collect_windows_server(sc, thresholds)
            results.append(status)
        except Exception as e:
            from src.models import ServerStatus
            status = ServerStatus(
                name=sc.get("name", "Unknown"),
                address=sc.get("address", "?"),
                os_family=os_family,
                status="red",
                status_text="Collector Error",
                errors=[f"Collection exception: {e}"],
            )
            results.append(status)
    return results


def save_history(report: StatusReport, html: str) -> None:
    timestamp = report.generated_at.strftime("%Y-%m-%d_%H%M%S")
    os.makedirs(HISTORY_DIR, exist_ok=True)

    html_path = os.path.join(HISTORY_DIR, f"status_report_{timestamp}.html")
    with open(html_path, "w") as f:
        f.write(html)

    json_path = os.path.join(HISTORY_DIR, f"status_report_{timestamp}.json")
    with open(json_path, "w") as f:
        json.dump(report.to_dict(), f, indent=2, default=str)

    latest_json = os.path.join(DATA_DIR, "latest_status.json")
    with open(latest_json, "w") as f:
        json.dump(report.to_dict(), f, indent=2, default=str)

    print(f"Report saved: {html_path}")
    print(f"Data saved: {json_path}")


def main():
    parser = argparse.ArgumentParser(
        description="EH Server Report - generates and sends HTML email status reports"
    )
    parser.add_argument("--mock", action="store_true", help="Use mock data instead of live collection")
    parser.add_argument("--send", action="store_true", help="Send the report via email")
    parser.add_argument("--print-json", action="store_true", help="Print report JSON to stdout")
    parser.add_argument("--server", type=str, help="Collect only a specific server by name")
    parser.add_argument("--linux-only", action="store_true", help="Collect only Linux servers")
    parser.add_argument("--windows-ssh", action="store_true", help="Collect only Windows servers with SSH")
    parser.add_argument("--all", action="store_true", help="Collect all servers")
    parser.add_argument("--include-backups", action="store_true", help="Include backup status checks")
    args = parser.parse_args()

    if not any([args.mock, args.server, args.linux_only, args.windows_ssh, args.all, args.include_backups]):
        args.mock = True
    if args.include_backups and not any([args.mock, args.server, args.linux_only, args.windows_ssh, args.all]):
        args.all = True

    config = load_yaml("servers.yaml")
    servers_config = config.get("servers", [])
    thresholds = load_yaml("thresholds.yaml")

    report = StatusReport()
    report.generated_at = datetime.now()

    if args.mock:
        report = build_mock_report()
    else:
        filtered = list(servers_config)
        if args.server:
            filtered = [s for s in filtered if s["name"] == args.server]
        if args.linux_only:
            filtered = [s for s in filtered if s.get("os_family") == "linux"]
        if args.windows_ssh:
            filtered = [s for s in filtered if s.get("os_family") == "windows" and s.get("ssh_enabled")]

        report.servers = collect_all(filtered, thresholds)

        if args.include_backups:
            server_lookup = {s["name"]: s["address"] for s in servers_config}
            backups_config = load_yaml("backups.yaml").get("backups", [])
            report.backups = collect_backup_status(backups_config, thresholds, server_lookup)

        manual_alerts = load_manual_events()
        report.alerts = manual_alerts

        _compute_summary(report)

    html = render_report(report)
    subject = generate_subject(report)

    save_history(report, html)

    if args.print_json:
        print(json.dumps(report.to_dict(), indent=2, default=str))

    if args.send:
        email_cfg = load_email_config()
        send_email(subject, html, save_path=os.path.join(HISTORY_DIR, "last_unsent.html"),
                   config=email_cfg)
    else:
        print("\n--- Email Preview ---")
        print(f"Subject: {subject}")
        print(f"To: <configured recipients>")
        print(f"HTML body: {len(html)} characters")
        print("Use --send to actually send the email.")

    print(f"\nOverall Status: {report.overall_status.upper()}")
    print(f"  UP: {report.summary_green}  PROBLEMS: {report.summary_yellow}  DOWN: {report.summary_red}")


if __name__ == "__main__":
    main()
