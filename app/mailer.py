import smtplib
import ssl
from email.message import EmailMessage

from app import config


def ready():
    return bool(config.SMTP_HOST and config.MAIL_FROM)


def send(to, subject, body, company):
    message = EmailMessage()
    message["From"] = config.MAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(f"{body}\n\n--\n{company}\nReply \"no\" if you do not want more emails from us.\n")
    if config.SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
    with server:
        if config.SMTP_PORT != 465:
            server.starttls(context=ssl.create_default_context())
        if config.SMTP_USER:
            server.login(config.SMTP_USER, config.SMTP_PASSWORD)
        server.send_message(message)
