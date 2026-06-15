#!/usr/bin/env bash
# Install the status report script in the user's crontab.
# Runs daily at 4:00 AM local time.
# Adjust the path to the project and venv as needed.

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VENV_PYTHON="${PROJECT_DIR}/venv/bin/python"
MAIN_SCRIPT="${PROJECT_DIR}/src/main.py"
CRON_JOB="0 4 * * * cd ${PROJECT_DIR} && ${VENV_PYTHON} ${MAIN_SCRIPT} --all --include-backups --send"

# Add to crontab if not already present
if crontab -l 2>/dev/null | grep -Fq "${MAIN_SCRIPT}"; then
    echo "Cron job already exists. Current crontab entry:"
    crontab -l | grep "${MAIN_SCRIPT}"
else
    (crontab -l 2>/dev/null; echo "${CRON_JOB}") | crontab -
    echo "Cron job installed:"
    echo "${CRON_JOB}"
fi

echo "Done."
