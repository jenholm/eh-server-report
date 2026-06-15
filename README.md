<p align="center">
  <img src="assets/eh-server-report-preview.png" alt="EH Server Report" width="800">
</p>

# EH Server Report

Collects health metrics from Linux and Windows servers over SSH and sends a daily HTML email status report with disk usage, system alerts, and backup status.

## Features

- SSH-based collection (paramiko) — no agents to install
- Linux & Windows support — shell commands for Linux, inline PowerShell for Windows
- Disk health with color-coded usage bars
- Backup monitoring via remote marker files
- Outlook-safe HTML email with inline CSS
- Per-server SSH user configuration
- Configurable alert thresholds
- Manual event logging for planned maintenance

## Prerequisites

### SSH on Target Servers

**Linux:**
```bash
sudo apt install openssh-server    # Debian/Ubuntu
sudo systemctl enable --now sshd
# Ensure port 22 is allowed through firewall
sudo ufw allow ssh
```

**Windows (Windows Server 2016/2019/2022 or Windows 10/11):**
```powershell
# Run as Administrator

# Install OpenSSH Server
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0

# Start the service
Start-Service sshd
Set-Service -Name sshd -StartupType 'Automatic'

# Allow SSH through Windows Firewall
New-NetFirewallRule -DisplayName 'OpenSSH Server (sshd)' `
  -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow

# Verify
Get-Service sshd
netstat -an | findstr :22
```

SSH authentication requires either `ssh_password` or `ssh_key_path` per server in `servers.yaml`. SSH credentials are not read from `email.env`.

### SMTP / Email

You need an SMTP account to send the email. Gmail app passwords work well:
1. Enable 2FA on your Google account
2. Generate an [app password](https://myaccount.google.com/apppasswords)
3. Use that as `SMTP_PASSWORD`

## Setup

```bash
# Clone or copy the project, then:
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Copy and edit configuration files
cp config/servers_example.yaml config/servers.yaml
cp config/backups_example.yaml config/backups.yaml
cp config/email_example.env config/email.env
```

Edit each config file per your environment:

### `config/email.env`

```
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-app-password
EMAIL_FROM=your-email@gmail.com
EMAIL_TO=recipient@example.com
```

### `config/servers.yaml`

Define each server with its address, OS family, SSH user, and assigned password:

```yaml
servers:
  - name: web-01
    os_family: linux
    address: 192.168.1.10
    ssh_enabled: true
    ssh_user: myuser
    ssh_password: "your-server-password"
    # ssh_key_path: ~/.ssh/id_ed25519  # alternate: key-based auth

  - name: nas-01
    os_family: windows
    address: 192.168.1.20
    ssh_enabled: true
    ssh_user: administrator
    ssh_password: "nas-password"
```

### `config/backups.yaml`

Define backup monitoring via marker files read over SSH:

```yaml
backups:
  - name: "My Project"
    source_server: nas-01
    source_path: "D:\\data\\project\\"
    method: marker_file
    marker_file: "\\\\nas-01\\C:\\backup_markers\\project_last_success.txt"
    marker_user: administrator
    # marker_password: "backup-reader"    # optional per-backup credential
    # marker_key_path: ~/.ssh/backup_key
    expected_frequency_hours: 24
```

Your backup script should write a timestamp to the marker file each run:
```
2026-06-15 03:00:00 SUCCESS
```

### `config/thresholds.yaml`

```yaml
disk:
  green_max_used_percent: 75    # below this = green
  yellow_max_used_percent: 90   # 75-90 = yellow, above 90 = red
backup:
  green_max_age_hours: 26
  yellow_max_age_hours: 72
  red_min_age_hours: 72
```

## Usage

```bash
source venv/bin/activate

# Mock report (no live collection)
python src/main.py

# Full live collection
python src/main.py --all

# Include backup status and send email
python src/main.py --all --include-backups --send

# Filter to a single server
python src/main.py --server web-01 --include-backups --send

# Linux-only or Windows SSH-only
python src/main.py --linux-only --send
python src/main.py --windows-ssh --send

# Print JSON instead of HTML
python src/main.py --all --include-backups --print-json
```

### Daily Cron

```bash
bash scripts/install_cron.sh
```

This installs a crontab entry that runs `--all --include-backups --send` daily at 4:00 AM.

### Manual Alerts

Log planned maintenance or incidents to `data/logs/manual_events.jsonl`:

```json
{"source": "manual", "severity": "warning", "message": "Rebooted web-01 for kernel update", "timestamp": "2026-06-15 14:00:00", "server": "web-01"}
```

Severity: `info`, `warning`, `upgrade`, `error`.

## Email Preview

The generated email looks like this (dark header, server status table, disk usage bars, backup status, alerts):

| Section | Content |
|---|---|
| **Header** | EH Server Report + timestamp |
| **Status** | Overall status badge + UP / PROBLEMS / DOWN counts |
| **Servers** | Name, status badge, OS, CPU/RAM, address, notes |
| **Disks** | Volume bars with used % for each server |
| **Backups** | Project name, source, last backup time, status |
| **Alerts** | System events, failed services, errors |
| **Footer** | EH Server Report by Enholm Heuristics |

## Project Structure

```
├── assets/                    # GitHub social preview image
├── config/
│   ├── email_example.env      # SMTP credentials template
│   ├── servers_example.yaml   # Server inventory template
│   ├── backups_example.yaml   # Backup definitions template
│   └── thresholds.yaml        # Alert thresholds (safe to commit)
├── src/
│   ├── main.py                # CLI entry point
│   ├── collect_linux.py       # Linux SSH collector
│   ├── collect_windows.py     # Windows SSH collector
│   ├── collect_backup_status.py  # Backup marker reader
│   ├── ssh_utils.py              # Shared SSH client management
│   ├── collect_alerts.py      # Manual event loader
│   ├── render_email.py        # Jinja2 HTML renderer
│   ├── send_email.py          # SMTP sender
│   └── models.py              # Dataclasses
├── templates/
│   └── status_email.html.j2
├── scripts/
│   ├── install_cron.sh
│   └── windows_collector.ps1
├── requirements.txt
├── LICENSE
├── VERSION
└── README.md
```

## License

MIT — see [LICENSE](LICENSE).

Built by [Enholm Heuristics](https://www.enholm.net).
