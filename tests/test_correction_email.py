import base64
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from database import create_database as db
from tests.test_core import TempEnv, jpeg_bytes
from utils import email_service, pdf_service, report_service


class TestCorrectionEmailWorkflow(TempEnv):
    def submit_request(self):
        from ai_model.classifier import Prediction

        with mock.patch.object(
            report_service,
            "predict",
            return_value=Prediction("Flood", 0.92, 0.92, "lite"),
        ), mock.patch("utils.email_service.requests.post") as send:
            result = report_service.submit_report(
                photo_bytes=jpeg_bytes(noise_seed=817),
                latitude=config.DEFAULT_LAT,
                longitude=config.DEFAULT_LON,
                severity="High",
                description="Storm drain overflowed onto the crossing.",
                landmark="North entrance",
                rainfall_choice="Heavy rain",
                now=self.now,
                request_correction=True,
                correction_note="Please inspect the drain and update the status.",
            )
        send.assert_not_called()
        return result

    def test_request_is_saved_pending_without_sending(self):
        result = self.submit_request()

        self.assertEqual(result["status"], "Verified")
        self.assertEqual(result["email_request"]["status"], "Pending Review")
        request = db.get_email_draft(result["email_request"]["email_id"])
        self.assertEqual(request["recipient"], "kempking579@gmail.com")
        self.assertEqual(request["request_type"], "correction")
        self.assertIn("North entrance", request["body"])
        self.assertIn("Storm drain overflowed", request["body"])
        self.assertIn("Please inspect the drain", request["request_note"])

    def test_pending_request_cannot_be_sent_before_admin_review(self):
        result = self.submit_request()
        email_id = result["email_request"]["email_id"]

        with mock.patch("utils.email_service.requests.post") as send:
            with self.assertRaisesRegex(email_service.EmailError, "waiting for admin review"):
                email_service.send_authority_email(email_id)
        send.assert_not_called()

    def test_approved_request_sends_details_and_photo_pdf(self):
        result = self.submit_request()
        email_id = result["email_request"]["email_id"]
        report = db.get_report(result["report"]["report_id"])
        db.update_correction_request_status(email_id, "Approved")

        with mock.patch.object(config, "ROOT", Path(self.tmp.name)):
            pdf_path = pdf_service.generate_complaint_pdf(report)
            self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF-"))
            self.assertGreater(pdf_path.stat().st_size, 1000)

            response = mock.Mock(ok=True, status_code=201)
            response.json.return_value = {"messageId": "test-message"}
            with (
                mock.patch.object(config, "BREVO_API_KEY", "test-key"),
                mock.patch.object(config, "EMAIL_SENDER_ADDRESS", "sender@example.com"),
                mock.patch("utils.email_service.requests.post", return_value=response) as send,
            ):
                result = email_service.send_authority_email(
                    email_id,
                    attachment_paths=[pdf_path],
                )

        payload = send.call_args.kwargs["json"]
        self.assertEqual(payload["to"][0]["email"], "kempking579@gmail.com")
        self.assertIn("Submitted:", payload["textContent"])
        self.assertIn("North entrance", payload["textContent"])
        self.assertIn("Storm drain overflowed", payload["textContent"])
        attachment = base64.b64decode(payload["attachment"][0]["content"])
        self.assertTrue(attachment.startswith(b"%PDF-"))
        self.assertTrue(result["success"])

    def test_pdf_generation_fails_instead_of_omitting_missing_photo(self):
        result = self.submit_request()
        report = dict(result["report"], photo_path="static/uploaded_photos/missing.jpg")

        with mock.patch.object(config, "ROOT", Path(self.tmp.name)):
            with self.assertRaisesRegex(FileNotFoundError, "photo is missing"):
                pdf_service.generate_complaint_pdf(report)


class TestCorrectionEmailMigration(unittest.TestCase):
    def test_existing_email_log_receives_request_columns(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "legacy.db"
            connection = sqlite3.connect(path)
            connection.execute(
                """CREATE TABLE authority_email_log (
                    email_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_id INTEGER NOT NULL,
                    recipient TEXT NOT NULL,
                    subject TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'Draft',
                    provider_message_id TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    sent_at TEXT
                )"""
            )
            connection.commit()
            connection.close()

            with mock.patch.object(db, "DB_PATH", path):
                db.initialize_database()
                row = db.get_connection()
                try:
                    columns = {
                        item["name"]
                        for item in row.execute("PRAGMA table_info(authority_email_log)")
                    }
                finally:
                    row.close()

        self.assertTrue({"request_type", "request_status", "request_note"} <= columns)


if __name__ == "__main__":
    unittest.main()
