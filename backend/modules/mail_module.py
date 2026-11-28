"""Transactional email via SMTP (Gmail App Password or any SMTP host)."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from html import escape

from config.config import settings

logger = logging.getLogger(__name__)


def mail_configured() -> bool:
    mail = settings.mail
    return bool(mail.enabled and mail.host and mail.username and mail.password and mail.from_address)


def send_email(*, to: str, subject: str, text_body: str, html_body: str | None = None) -> dict:
    """Send one email. Returns {ok, skipped?, error?}."""
    mail = settings.mail
    if not mail.enabled:
        logger.info("Mail disabled; skipping send to %s subject=%r", to, subject)
        return {"ok": True, "skipped": True, "reason": "MAIL_ENABLED=false"}
    if not mail_configured():
        logger.warning("Mail not configured; cannot send to %s", to)
        return {"ok": False, "error": "Mail is not configured."}

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{mail.from_name} <{mail.from_address}>" if mail.from_name else mail.from_address
    msg["To"] = to
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    password = (mail.password or "").replace(" ", "")
    try:
        if mail.use_tls:
            with smtplib.SMTP(mail.host, mail.port, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
                smtp.login(mail.username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP_SSL(mail.host, mail.port, context=ssl.create_default_context(), timeout=30) as smtp:
                smtp.login(mail.username, password)
                smtp.send_message(msg)
        logger.info("Email sent to %s subject=%r", to, subject)
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001 — surface as soft failure to callers
        logger.exception("Email send failed to %s: %s", to, exc)
        return {"ok": False, "error": str(exc)}


# ---- Email templates -----------------------------------------------------------
# Table-based layout with inline styles: the only approach that renders
# consistently in Gmail, Outlook and Apple Mail. Every dynamic value is
# HTML-escaped. Colors follow the Hexaware brand tokens.
_BRAND_BLUE = "#3c2cda"
_BRAND_DARK = "#07125e"
_BRAND_TEAL = "#14cbde"
_TEXT = "#040d43"
_MUTED = "#535983"
_BG = "#eeeff2"
_BORDER = "#cbd0e5"
_FONT = "'Helvetica Neue', Helvetica, Arial, sans-serif"


def _product_name() -> str:
    return settings.mail.from_name or "CodePilot"


def _first_name(full_name: str) -> str:
    name = (full_name or "").strip()
    return name.split()[0] if name else "there"


def _button(url: str, label: str) -> str:
    return (
        '<table role="presentation" cellspacing="0" cellpadding="0" border="0" style="margin:8px 0 24px;">'
        f'<tr><td style="border-radius:999px;background:{_BRAND_BLUE};">'
        f'<a href="{escape(url, quote=True)}" target="_blank" '
        f'style="display:inline-block;padding:14px 32px;font-family:{_FONT};font-size:15px;font-weight:600;'
        f'color:#ffffff;text-decoration:none;border-radius:999px;">{escape(label)}</a>'
        "</td></tr></table>"
    )


def _details(rows: list[tuple[str, str]]) -> str:
    """A light panel of label/value pairs (values may contain prepared HTML)."""
    cells = "".join(
        f'<tr><td style="padding:8px 0;font-family:{_FONT};font-size:13px;color:{_MUTED};width:42%;'
        f'vertical-align:top;">{escape(label)}</td>'
        f'<td style="padding:8px 0;font-family:{_FONT};font-size:14px;color:{_TEXT};font-weight:600;'
        f'vertical-align:top;">{value}</td></tr>'
        for label, value in rows
    )
    return (
        f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
        f'style="background:{_BG};border-radius:8px;margin:0 0 24px;">'
        f'<tr><td style="padding:16px 20px;"><table role="presentation" width="100%" cellspacing="0" '
        f'cellpadding="0" border="0">{cells}</table></td></tr></table>'
    )


def _code(value: str) -> str:
    return (
        f'<span style="font-family:Consolas,Menlo,monospace;font-size:16px;letter-spacing:2px;'
        f'color:{_BRAND_BLUE};">{escape(value)}</span>'
    )


def _layout(*, preheader: str, heading: str, body_html: str) -> str:
    """Wrap content in the branded shell: header band, white card, footer."""
    product = escape(_product_name())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{escape(heading)}</title>
</head>
<body style="margin:0;padding:0;background:{_BG};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{escape(preheader)}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:{_BG};">
  <tr><td align="center" style="padding:32px 16px;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:560px;">
      <tr><td style="background:{_BRAND_DARK};background-image:linear-gradient(135deg,{_BRAND_BLUE},{_BRAND_DARK});
                     border-radius:12px 12px 0 0;padding:24px 32px;">
        <span style="font-family:{_FONT};font-size:18px;font-weight:600;color:#ffffff;letter-spacing:0.5px;">{product}</span>
        <span style="font-family:{_FONT};font-size:12px;color:{_BRAND_TEAL};padding-left:8px;">by Hexaware</span>
      </td></tr>
      <tr><td style="background:#ffffff;border:1px solid {_BORDER};border-top:0;border-radius:0 0 12px 12px;padding:32px;">
        <h1 style="margin:0 0 16px;font-family:{_FONT};font-size:22px;font-weight:600;line-height:1.3;color:{_TEXT};">{escape(heading)}</h1>
        {body_html}
      </td></tr>
      <tr><td align="center" style="padding:20px 16px;font-family:{_FONT};font-size:12px;line-height:1.6;color:{_MUTED};">
        This is an automated message from {product}. Please do not reply to this email.<br>
        If you were not expecting it, you can safely ignore it.
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>"""


def _p(text_html: str, *, muted: bool = False, small: bool = False) -> str:
    color = _MUTED if muted else _TEXT
    size = "13px" if small else "15px"
    return f'<p style="margin:0 0 16px;font-family:{_FONT};font-size:{size};line-height:1.6;color:{color};">{text_html}</p>'


def _link_fallback(url: str) -> str:
    safe = escape(url, quote=True)
    return _p(
        "If the button does not work, copy and paste this link into your browser:<br>"
        f'<a href="{safe}" style="color:{_BRAND_BLUE};word-break:break-all;">{escape(url)}</a>',
        muted=True, small=True,
    )


def admin_invite_email_bodies(
    *,
    org_name: str,
    admin_name: str,
    setup_url: str,
    invite_code: str,
) -> tuple[str, str]:
    """Invitation for a new organization admin to set their password."""
    product = _product_name()
    first = _first_name(admin_name)
    text = (
        f"Hello {first},\n\n"
        f"You have been invited to join {product} as an administrator for {org_name}.\n\n"
        "As an administrator, you can create assessments, invite candidates and review their results.\n\n"
        "To get started, open the link below and set your password:\n"
        f"{setup_url}\n\n"
        f"Your invite code: {invite_code}\n\n"
        "Once your password is set, sign in from the organization login page using this email address.\n\n"
        "Kind regards,\n"
        f"The {product} team\n"
    )
    body = (
        _p(f"Hello {escape(first)},")
        + _p(
            f"You have been invited to join {escape(product)} as an administrator for "
            f"<strong>{escape(org_name)}</strong>."
        )
        + _p("As an administrator, you can create assessments, invite candidates and review their results.")
        + _p("To get started, set your password using the button below.")
        + _button(setup_url, "Set your password")
        + _details([("Organization", escape(org_name)), ("Invite code", _code(invite_code))])
        + _p("Once your password is set, sign in from the organization login page using this email address.")
        + _p(f"Kind regards,<br>The {escape(product)} team")
        + _link_fallback(setup_url)
    )
    html = _layout(
        preheader=f"Set your password to start managing assessments for {org_name}.",
        heading=f"Welcome to {product}",
        body_html=body,
    )
    return text, html


def invite_email_bodies(
    *,
    org_name: str,
    assessment_name: str,
    candidate_name: str,
    invite_url: str,
    access_code: str,
    duration_min: int,
    challenge_count: int,
) -> tuple[str, str]:
    """Invitation for a candidate to take a coding assessment."""
    product = _product_name()
    first = _first_name(candidate_name)
    duration = f"{duration_min} minute" if duration_min == 1 else f"{duration_min} minutes"
    text = (
        f"Hello {first},\n\n"
        f"{org_name} has invited you to take the coding assessment \"{assessment_name}\".\n\n"
        "Assessment details:\n"
        f"  Challenges: {challenge_count}\n"
        f"  Duration: about {duration}\n\n"
        "To begin, open your personal link:\n"
        f"{invite_url}\n\n"
        "Sign in with:\n"
        "  Email: the address this message was sent to\n"
        f"  Access code: {access_code}\n\n"
        "Before you start:\n"
        "  - Use a laptop or desktop computer with a stable internet connection.\n"
        "  - Make sure your webcam and microphone are working.\n"
        "  - Find a quiet place where you will not be interrupted.\n\n"
        "Please keep your access code private. It is linked to you alone.\n\n"
        "We wish you the very best of luck.\n\n"
        "Kind regards,\n"
        f"The {org_name} hiring team\n"
    )
    tips = (
        f'<ul style="margin:0 0 24px;padding-left:20px;font-family:{_FONT};font-size:14px;line-height:1.7;color:{_TEXT};">'
        "<li>Use a laptop or desktop computer with a stable internet connection.</li>"
        "<li>Make sure your webcam and microphone are working.</li>"
        "<li>Find a quiet place where you will not be interrupted.</li>"
        "</ul>"
    )
    body = (
        _p(f"Hello {escape(first)},")
        + _p(
            f"<strong>{escape(org_name)}</strong> has invited you to take the coding assessment "
            f"<strong>{escape(assessment_name)}</strong>."
        )
        + _details([
            ("Assessment", escape(assessment_name)),
            ("Challenges", str(challenge_count)),
            ("Duration", f"About {escape(duration)}"),
            ("Access code", _code(access_code)),
        ])
        + _p("When you are ready, open your personal assessment link and sign in with this email address and your access code.")
        + _button(invite_url, "Start your assessment")
        + f'<p style="margin:0 0 8px;font-family:{_FONT};font-size:15px;font-weight:600;color:{_TEXT};">Before you start</p>'
        + tips
        + _p("Please keep your access code private. It is linked to you alone.", muted=True)
        + _p("We wish you the very best of luck.")
        + _p(f"Kind regards,<br>The {escape(org_name)} hiring team")
        + _link_fallback(invite_url)
    )
    html = _layout(
        preheader=f"{org_name} has invited you to the {assessment_name} coding assessment.",
        heading="You're invited to a coding assessment",
        body_html=body,
    )
    return text, html
