import os
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from dotenv import load_dotenv

ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "email.env")


def load_email_config() -> dict | None:
    load_dotenv(ENV_PATH)
    config = {
        "host": os.getenv("SMTP_HOST"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER"),
        "password": os.getenv("SMTP_PASSWORD"),
        "mail_from": os.getenv("MAIL_FROM"),
        "mail_to": os.getenv("MAIL_TO"),
    }
    missing = [k for k, v in config.items() if not v]
    if missing:
        print(f"Warning: Missing email config variables: {missing}")
        return None
    return config


def send_email(
    subject: str,
    html_body: str,
    text_fallback: str = "",
    config: dict | None = None,
    save_path: str | None = None,
) -> bool:
    if config is None:
        config = load_email_config()
    if config is None:
        print("Email config not available. Saving report locally instead.")
        if save_path:
            _save_report(save_path, html_body)
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = config["mail_from"]
        msg["To"] = config["mail_to"]

        if text_fallback:
            msg.attach(MIMEText(text_fallback, "plain"))
        msg.attach(MIMEText(html_body, "html"))

        context = ssl.create_default_context()
        port = config["port"]
        if port == 465:
            with smtplib.SMTP_SSL(config["host"], port, context=context) as server:
                server.login(config["user"], config["password"])
                server.sendmail(config["mail_from"], [config["mail_to"]], msg.as_string())
        else:
            with smtplib.SMTP(config["host"], port) as server:
                server.starttls(context=context)
                server.login(config["user"], config["password"])
                server.sendmail(config["mail_from"], [config["mail_to"]], msg.as_string())

        print(f"Email sent to {config['mail_to']}")
        return True

    except Exception as e:
        print(f"Failed to send email: {e}")
        if save_path:
            _save_report(save_path, html_body)
        return False


def _save_report(path: str, html_body: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(html_body)
    print(f"Report saved to {path}")
