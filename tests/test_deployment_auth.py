import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from tests.test_pages_smoke import make_stubs


class TestAdminCredentials(unittest.TestCase):
    def test_missing_or_example_credentials_disable_admin_access(self):
        for values in (
            {"ADMIN_USERNAME": "", "ADMIN_PASSWORD": ""},
            {"ADMIN_USERNAME": "operator", "ADMIN_PASSWORD": "change_this_password"},
        ):
            with self.subTest(values=values), mock.patch.dict(os.environ, values):
                self.assertFalse(config.admin_credentials_configured())

    def test_explicit_credentials_enable_admin_access(self):
        with mock.patch.dict(os.environ, {
            "ADMIN_USERNAME": "operator",
            "ADMIN_PASSWORD": "a-unique-deployment-password",
        }):
            self.assertTrue(config.admin_credentials_configured())

    def test_admin_page_stops_before_rendering_privileged_content(self):
        stubs = make_stubs()
        for module in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[module]
        with mock.patch.dict(sys.modules, stubs):
            from app import admin_page
            with mock.patch.object(config, "admin_credentials_configured", return_value=False):
                admin_page.render()
        rendered = "\n".join(stubs["streamlit"].rendered)
        self.assertIn("Operator sign-in", rendered)
        self.assertNotIn("Verify queued citizen reports", rendered)


if __name__ == "__main__":
    unittest.main()
