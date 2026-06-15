import os
from datetime import datetime

from jinja2 import Environment, FileSystemLoader

from src.models import StatusReport

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
TEMPLATE_NAME = "status_email.html.j2"


def _enrich_server(server):
    server.os_display = server.os_name or server.os_hint or "Unknown"
    if server.os_version:
        server.os_display += f" ({server.os_version})"
    server.cpu_display = server.cpu or server.cpu_hint or "Unknown"
    server.ram_display = f"{server.ram_total_gb or server.ram_hint_gb or '?'} GB RAM"
    return server


def render_report(report: StatusReport) -> str:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR))
    template = env.get_template(TEMPLATE_NAME)

    for s in report.servers:
        _enrich_server(s)

    generated_at = report.generated_at.strftime("%Y-%m-%d %H:%M")

    html = template.render(
        generated_at=generated_at,
        overall_status=report.overall_status,
        summary_green=report.summary_green,
        summary_yellow=report.summary_yellow,
        summary_red=report.summary_red,
        servers=report.servers,
        backups=report.backups,
        global_alerts=report.alerts,
    )
    return html


def generate_subject(report: StatusReport) -> str:
    dt = report.generated_at.strftime("%Y-%m-%d %H:%M")
    return f"EH Server Report - {dt}"
