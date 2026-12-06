"""Turns an AI prediction (+ safety flags) into Verified / Needs Review / Rejected."""
import config


def decide_status(prediction, confidence, flags=None):
    flags = list(flags or [])
    reasons = []
    conf = float(confidence or 0)
    if prediction not in ("Flood", "Non-Flood"):
        return "Needs Review", ["AI model unavailable — manual review required."] + flags
    if prediction == "Flood":
        if conf >= config.VERIFY_THRESHOLD:
            status = "Verified"
            reasons.append(f"AI is {conf:.0%} sure the photo shows flooding.")
        elif conf >= config.REVIEW_THRESHOLD:
            status = "Needs Review"
            reasons.append(f"AI is only {conf:.0%} sure — a human should check.")
        else:
            status = "Rejected"
            reasons.append(f"Flood confidence {conf:.0%} is below {config.REVIEW_THRESHOLD:.0%}.")
    else:
        if conf >= config.VERIFY_THRESHOLD:
            status = "Rejected"
            reasons.append(f"AI is {conf:.0%} sure the photo does NOT show flooding.")
        else:
            status = "Needs Review"
            reasons.append(f"AI leans Non-Flood but only at {conf:.0%} — a human should check.")
    if flags and status == "Verified":
        status = "Needs Review"  # a safety flag stops automatic verification
    return status, reasons + flags
