
import base64
import requests
import config


def send_complaint_email(recipient, subject, body, pdf_path):
    if not config.brevo_email_configured():
        raise ValueError("Brevo is not configured. Check your .env file.")

    with open(pdf_path, "rb") as f:
        pdf_data = base64.b64encode(f.read()).decode("utf-8")

    payload = {
        "sender": {
            "name": config.EMAIL_SENDER_NAME,
            "email": config.EMAIL_SENDER_ADDRESS
        },
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": body,
        "attachment": [{
            "name": pdf_path.name,
            "content": pdf_data
        }]
    }

    response = requests.post(
        config.BREVO_API_URL,
        headers={
            "api-key": config.BREVO_API_KEY,
            "Content-Type": "application/json",
            "accept": "application/json"
        },
        json=payload,
        timeout=config.BREVO_API_TIMEOUT
    )

    if response.status_code not in (200, 201, 202):
        raise RuntimeError(
            f"Brevo error {response.status_code}: {response.text[:1000]}"
        )

    return response.json().get("messageId", "Accepted by Brevo")
