"""Email the journal to the Kindle through Gmail."""

import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

SETTINGS = ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "KINDLE_EMAIL")


def missing_settings() -> list[str]:
    return [name for name in SETTINGS if not os.environ.get(name)]


def compose(path: Path, sender: str, recipient: str) -> EmailMessage:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, recipient, path.stem
    message.set_content("Your journal is attached.")
    message.add_attachment(
        path.read_bytes(), maintype="application", subtype="epub+zip", filename=path.name)
    return message


def send(path: Path) -> None:
    sender = os.environ["GMAIL_ADDRESS"].strip()
    # Google shows app passwords in groups of four separated by spaces.
    password = "".join(os.environ["GMAIL_APP_PASSWORD"].split())
    message = compose(path, sender, os.environ["KINDLE_EMAIL"].strip())
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=120) as server:
        server.login(sender, password)
        server.send_message(message)
