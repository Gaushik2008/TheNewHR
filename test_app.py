import os, unittest
from unittest.mock import patch

os.environ["THENEWHR_DB"] = ":memory:"
os.environ.pop("SMTP_HOST", None)
import app


class Workflow(unittest.TestCase):
    def setUp(self):
        app.db.execute("delete from cases")
        app.db.execute("delete from busy")
        self.c = app.run(
            dict(
                action="screen",
                jd="Python SQL",
                resume="Dana Lee\nExample University\nBuilt Python tools.",
            )
        )["cases"][0]
        self.t = "2099-12-01T09:00"

    def do(self, action, **kw):
        self.c = app.run(
            dict(action=action, id=self.c["id"], version=self.c["version"], **kw)
        )["cases"][0]

    def test_privacy(self):
        self.assertNotIn("Dana", str(self.c))
        self.assertNotIn("University", str(self.c))
        self.assertEqual(self.c["rows"][0]["quote"], [3, "Built Python tools."])

    def test_unavailable(self):
        with patch("app.github", side_effect=OSError):
            self.do("verify", handle="example")
        self.assertFalse(self.c["rows"][0]["signal"])
        self.assertTrue(self.c["rows"][0]["quote"])

    def test_clash_after_plan(self):
        self.do("plan", request="schedule an interview", time=self.t)
        self.do("busy", time=self.t)
        with self.assertRaisesRegex(ValueError, "Calendar changed"):
            self.do("approve", confirm="Interview")

    def test_adjacent(self):
        self.do("busy", time=self.t)
        self.assertTrue(app.free("2099-12-01T09:45"))
        self.assertFalse(app.free("2099-12-01T09:44"))

    def test_decline(self):
        self.do("plan", request="reject application")
        with self.assertRaises(ValueError):
            self.do("approve", confirm="Update")
        self.do("approve", confirm="Decline")
        self.assertEqual(self.c["status"], "Closed")
        with self.assertRaises(ValueError):
            self.do("approve", confirm="Decline")

    def test_update(self):
        self.do("plan", request="send a status update")
        self.do("approve", confirm="Update")
        self.assertEqual(self.c["outbox"][0]["delivery"], "Local outbox")

    def test_unknown(self):
        with self.assertRaises(ValueError):
            self.do("plan", request="???")

    def test_tampered_quote(self):
        with patch(
            "app.screen",
            return_value=[dict(skill="SQL", quote=[1, "Built SQL tools."])],
        ):
            self.do("screen", resume="Built Python tools.")
        self.assertIsNone(self.c["rows"][0]["quote"])

    def test_repository_ownership(self):
        import io

        fixture = b'[{"language":"Python","fork":false,"owner":{"login":"demo"}},{"language":"SQL","fork":true,"owner":{"login":"demo"}}]'
        with patch("app.urlopen", return_value=io.BytesIO(fixture)):
            self.do("verify", handle="demo")
        self.assertTrue(self.c["rows"][0]["signal"])
        self.assertFalse(self.c["rows"][1]["signal"])

    def test_mail_approval(self):
        with patch.dict(
            os.environ,
            SMTP_HOST="mail.example.org",
            SMTP_USER="sender@example.org",
            SMTP_PASSWORD="test",
        ), patch("app.smtplib.SMTP_SSL") as smtp:
            self.do("plan", request="reject application")
            smtp.assert_not_called()
            self.do("approve", confirm="Decline", to="demo@example.org")
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()
