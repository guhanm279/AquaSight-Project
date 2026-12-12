
"""AquaSight transactional email service using Brevo.

Emails are sent only when explicitly requested by an authenticated admin.
Drafts and delivery outcomes are stored in the existing SQLite database.
"""

import base64
import re
from pathlib import Path

import requests

import config
from database import create_database as db
from utils.time_utils import now_utc, to_iso


EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


class EmailError(ValueError):
    """Safe email-service error suitable for admin display."""


def validate_email_address(address):
    """Validate a manually entered recipient address."""
    address = (address or "").strip()

    if not address:
        raise EmailError("Please enter a recipient email address.")

    if len(address) > 254 or not EMAIL_PATTERN.fullmatch(address):
        raise EmailError("Please enter a valid email address.")

    return address


def brevo_configured():
    """Check whether Brevo sender credentials are available."""
    return config.brevo_email_configured()


def _prepare_attachments(attachment_paths):
    """Convert local files into Brevo-compatible base64 attachments."""
    attachments = []

    for path in attachment_paths or []:
        path = Path(path)

        if not path.is_file():
            raise EmailError(f"Attachment not found: {path.name}")

        if path.suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".png"}:
            raise EmailError(
                f"Unsupported attachment format: {path.suffix}"
            )

        content = path.read_bytes()

        if not content:
            raise EmailError(f"Attachment is empty: {path.name}")

        attachments.append({
            "name": path.name,
            "content": base64.b64encode(content).decode("ascii"),
        })

    return attachments


def _record_failure(email_id, message):
    """Save a failed delivery attempt without hiding the original error."""
    try:
        db.mark_email_failed(
            email_id,
            to_iso(now_utc()),
            str(message)[:2000],
        )
    except Exception:
        pass


def send_authority_email(email_id, attachment_paths=None):
    """Send an approved admin-reviewed email through Brevo.

    Args:
        email_id: Existing authority_email_log record ID.
        attachment_paths: Local PDF/photo paths to attach.

    Returns:
        Dictionary containing success, message and provider_message_id.

    Raises:
        EmailError: For invalid drafts, configuration or delivery failures.
    """

    # 1. Retrieve saved email draft.
    email = db.get_email_draft(email_id)

    if not email:
        raise EmailError("Email draft not found.")

    if email["status"] == "Sent":
        raise EmailError(
            "This email has already been sent. Duplicate sending is blocked."
        )

    if email["status"] not in ("Draft", "Failed"):
        raise EmailError("This email is not available for sending.")

    if email.get("request_type") == "correction":
        if email.get("request_status") == "Pending Review":
            raise EmailError("This correction request is waiting for admin review.")
        if email.get("request_status") != "Approved":
            raise EmailError("This correction request was not approved for sending.")
        if email["recipient"].strip() != config.CORRECTION_DEPARTMENT_EMAIL:
            raise EmailError("The correction request recipient does not match the configured department address.")

    # 2. Validate recipient and message.
    recipient = validate_email_address(email["recipient"])
    subject = (email.get("subject") or "").strip()
    body = (email.get("body") or "").strip()

    if not subject:
        raise EmailError("Email subject cannot be empty.")

    if "\r" in subject or "\n" in subject:
        raise EmailError("Email subject contains invalid characters.")

    if not body:
        raise EmailError("Email message cannot be empty.")

    if len(subject) > 255:
        raise EmailError("Email subject is too long.")

    if not config.brevo_email_configured():
        raise EmailError(
            "Brevo is not configured. Check BREVO_API_KEY and "
            "EMAIL_SENDER_ADDRESS in your .env file."
        )

    # 3. Prepare attachments.
    attachments = _prepare_attachments(attachment_paths)

    # 4. Construct Brevo request.
    payload = {
        "sender": {
            "name": config.EMAIL_SENDER_NAME,
            "email": config.EMAIL_SENDER_ADDRESS,
        },
        "to": [
            {
                "email": recipient,
            }
        ],
        "subject": subject,
        "textContent": body,
    }

    if attachments:
        payload["attachment"] = attachments

    headers = {
        "accept": "application/json",
        "api-key": config.BREVO_API_KEY,
        "content-type": "application/json",
    }

    # 5. Send only after an explicit admin action.
    try:
        response = requests.post(
            config.BREVO_API_URL,
            headers=headers,
            json=payload,
            timeout=config.BREVO_API_TIMEOUT,
        )

        if not response.ok:
            try:
                detail = response.json().get("message", response.text)
            except (ValueError, AttributeError):
                detail = response.text

            message = (
                f"Brevo rejected the email "
                f"(HTTP {response.status_code}): {str(detail)[:1000]}"
            )

            _record_failure(email_id, message)
            raise EmailError(message)

        # Brevo normally returns a messageId for an accepted request.
        try:
            result = response.json()
        except ValueError:
            result = {}

        provider_message_id = result.get("messageId")

        # 6. Record successful provider acceptance.
        sent_at = to_iso(now_utc())

        db.mark_email_sent(
            email_id,
            sent_at,
            provider_message_id,
        )

        return {
            "success": True,
            "message": "Email successfully accepted by Brevo.",
            "provider_message_id": provider_message_id,
            "sent_at": sent_at,
        }

    except requests.Timeout:
        message = (
            "Brevo request timed out. Delivery is uncertain; "
            "check Brevo logs before retrying."
        )
        _record_failure(email_id, message)
        raise EmailError(message)

    except requests.RequestException:
        message = "Could not connect to Brevo. Check your internet connection."
        _record_failure(email_id, message)
        raise EmailError(message)
