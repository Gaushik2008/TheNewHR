"""Regression checks for human-controlled, evidence-only hiring workflows."""
import unittest
from unittest.mock import patch
from test_app import app


class SafetyRegressions(unittest.TestCase):
    def setUp(self):
        app.db.execute("delete from cases")
        app.db.execute("delete from busy")
        self.case = app.run(dict(action="screen", jd="Java Python",
                                 resume="Built JavaScript tools.\nBuilt Python tools."))["cases"][0]

    def act(self, action, **kwargs):
        return app.run(dict(action=action, id=self.case["id"],
                            version=self.case["version"], **kwargs))["cases"][0]

    def test_invalid_citation_bounds(self):
        for index in (0, -1, 99, True, "1"):
            with self.subTest(index=index), patch("app.screen", return_value=[
                dict(skill="Python", quote=[index, "Built Python tools."])
            ]):
                result = app.run(dict(action="screen", jd="Python",
                                      resume="Built Python tools."))["cases"][0]
                self.assertIsNone(result["rows"][0]["quote"])

    def test_invalid_action(self):
        for payload in ([], None, {}, {"action": "unknown"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                app.run(payload)

    def test_language_boundary(self):
        rows = {row["skill"].lower(): row for row in self.case["rows"]}
        self.assertFalse(rows["java"]["quote"])
        self.assertTrue(rows["python"]["quote"])

    def test_public_signals_do_not_change_resume_evidence(self):
        before = [(row["skill"], row["quote"]) for row in self.case["rows"]]
        with patch("app.github", side_effect=OSError):
            after = self.act("verify", handle="example")
        self.assertEqual(before, [(row["skill"], row["quote"]) for row in after["rows"]])

    def test_stale_approval_is_rejected(self):
        planned = self.act("plan", request="send a status update")
        with self.assertRaises(ValueError):
            self.act("approve", confirm="Update")
        self.case = planned
        self.assertEqual(self.act("approve", confirm="Update")["outbox"][0]["delivery"],
                         "Local outbox")


if __name__ == "__main__":
    unittest.main()
