"""Transactional email delivery service for password resets and user notifications."""

from email.message import EmailMessage
import logging
import smtplib
import ssl

from app.core.config import get_settings

logger = logging.getLogger("hiringwala.email")


def is_email_delivery_configured() -> bool:
    """Returns True when SMTP host configuration is available."""
    settings = get_settings()
    return bool((getattr(settings, "smtp_host", None) or "").strip())


def send_email_message(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> bool:
    """Sends a transactional email via configured SMTP settings.

    Fails gracefully and never logs recipient tokens, secrets, or email bodies.
    """
    settings = get_settings()
    host = (getattr(settings, "smtp_host", None) or "").strip()
    if not host:
        logger.info("Transactional email delivery skipped because SMTP_HOST is not configured.")
        return False

    from_email = (
        getattr(settings, "smtp_from_email", None)
        or getattr(settings, "smtp_username", None)
        or "no-reply@hiringwala.local"
    ).strip()
    from_name = (getattr(settings, "smtp_from_name", None) or "HiringWala").strip()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{from_name} <{from_email}>"
    msg["To"] = to_email.strip()
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    port = int(getattr(settings, "smtp_port", 587) or 587)
    use_ssl = bool(getattr(settings, "smtp_use_ssl", False))
    use_tls = bool(getattr(settings, "smtp_use_tls", True))
    username = getattr(settings, "smtp_username", None)
    password = getattr(settings, "smtp_password", None)

    context = ssl.create_default_context()
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=10, context=context) as server:
                if username and password:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as server:
                server.ehlo()
                if use_tls:
                    server.starttls(context=context)
                    server.ehlo()
                if username and password:
                    server.login(username, password)
                server.send_message(msg)
        logger.info("Transactional email dispatched successfully (subject=%s).", subject)
        return True
    except Exception as exc:
        logger.warning("Transactional email delivery failed (%s).", type(exc).__name__)
        return False


def send_password_reset_email(
    *,
    to_email: str,
    full_name: str,
    reset_url: str,
    portal: str,
    expires_minutes: int,
) -> bool:
    """Delivers a portal-specific password reset email without logging tokens."""
    portal_label = "Recruiter / HR Portal" if portal == "hr" else "Candidate Portal"
    safe_name = (full_name or "there").strip()
    subject = f"HiringWala {portal_label} — Reset Your Password"

    text_body = (
        f"Hi {safe_name},\n\n"
        f"We received a request to reset the password for your HiringWala {portal_label} account.\n\n"
        f"Open the link below within {expires_minutes} minutes to set a new password:\n"
        f"{reset_url}\n\n"
        f"This link is single-use and will expire in {expires_minutes} minutes. "
        "If you did not request a password reset, you can safely ignore this email."
    )

    html_body = (
        f"<p>Hi {safe_name},</p>"
        f"<p>We received a request to reset the password for your HiringWala <strong>{portal_label}</strong> account.</p>"
        f"<p><a href=\"{reset_url}\">Reset Password</a></p>"
        f"<p>This single-use link expires in {expires_minutes} minutes. "
        "If you did not request this change, no further action is needed.</p>"
    )

    return send_email_message(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


def send_notification_email(
    *,
    to_email: str,
    full_name: str,
    title: str,
    message: str,
    link: str | None = None,
) -> bool:
    """Delivers a notification email when SMTP is configured and user opted in."""
    settings = get_settings()
    safe_name = (full_name or "there").strip()
    frontend_base = (getattr(settings, "frontend_url", None) or "http://localhost:5173").rstrip("/")
    target_url = f"{frontend_base}{link}" if link and link.startswith("/") else frontend_base

    text_body = (
        f"Hi {safe_name},\n\n"
        f"{title}\n"
        f"{message}\n\n"
        f"View in HiringWala: {target_url}\n"
    )
    html_body = (
        f"<p>Hi {safe_name},</p>"
        f"<p><strong>{title}</strong></p>"
        f"<p>{message}</p>"
        f"<p><a href=\"{target_url}\">Open HiringWala</a></p>"
    )

    return send_email_message(
        to_email=to_email,
        subject=f"HiringWala — {title}",
        text_body=text_body,
        html_body=html_body,
    )
