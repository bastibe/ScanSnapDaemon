from datetime import datetime
import unittest
from unittest.mock import patch

import inference
from output import DEFAULT_PATTERN, DOCUMENT_PATTERN, filename
from scansnap import document_name


class NamingTest(unittest.TestCase):
    now = datetime(2026, 6, 18, 12, 34, 56)
    config = {"provider": "hetzner", "model": "test"}

    def test_components(self):
        fields = {"date": "2021-12-01", "sender": 'Müller/Fuchs: Berlin',
                  "subject": 'Angebot <A> | "1"\nRückfrage?'}
        name = filename(DOCUMENT_PATTERN, self.now, fields)
        self.assertTrue(name.startswith("2021-12-01 Müller-Fuchs- Berlin"))
        self.assertNotRegex(name, r'[<>:"/\\|?*\n]')
        self.assertEqual(filename("{company}", self.now, {"sender": "con"}), "_con.pdf")
        self.assertEqual(filename("{document_date}", self.now, {"date": "2026-02-31"}),
                         "2026-06-18.pdf")
        self.assertLessEqual(len(filename(DOCUMENT_PATTERN, self.now,
            {"sender": "Ä" * 200, "subject": "文" * 200}).encode()), 234)

    @patch("inference.from_pdf")
    def test_opt_in_and_fallback(self, extract):
        for config, pattern in [(None, DOCUMENT_PATTERN), (self.config, DEFAULT_PATTERN)]:
            self.assertEqual(document_name(None, pattern, self.now, config), "2026-06-18 123456.pdf")
        disabled = dict(self.config, enabled=False)
        self.assertEqual(document_name(None, DOCUMENT_PATTERN, self.now, disabled),
                         "2026-06-18 123456.pdf")
        self.assertEqual(document_name(None, "Letter {year}", self.now, disabled), "Letter 2026.pdf")
        extract.assert_not_called()
        extract.side_effect = TimeoutError
        self.assertEqual(document_name(None, DOCUMENT_PATTERN, self.now, self.config),
                         "2026-06-18 123456.pdf")

    @patch("inference.http.client.HTTPSConnection")
    def test_fixed_endpoint_and_no_redirects(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 302
        with self.assertRaises(ValueError):
            inference.load_models(self.config, "synthetic-token")
        connect.assert_called_once_with("inference.hetzner.com", None, timeout=20)
        self.assertEqual(connect.return_value.request.call_count, 1)
        self.assertIn("Bearer synthetic-token", str(connect.return_value.request.call_args))

    def test_local_only(self):
        for url in ["http://example.org:8080/v1", "http://localhost@evil.com:8080/v1"]:
            with self.assertRaises(ValueError):
                inference.endpoint("local", url)

    @patch("inference.request")
    def test_input_limit_and_json(self, request):
        result = '{"date":"2026-02-30","sender":"Example","subject":null}'
        request.return_value = {"choices": [{"message": {"content": result}}]}
        fields = inference.extract("x" * 30000, self.config)
        self.assertEqual(fields, {"sender": "Example"})
        self.assertLessEqual(len(request.call_args.args[1]["messages"][1]["content"]), 16000)

    @patch("inference.request")
    def test_explicit_subject_precedes_summary(self, request):
        import json
        heading = "Änderung der Abschlagszahlungen für die Lieferung von Strom ab Januar"
        for subject in (heading, None, "  "):
            reply = json.dumps({"subject": subject, "summary": "Stromabschlag"})
            request.return_value = {"choices": [{"message": {"content": reply}}]}
            text = f"Betreff: {heading}" if subject == heading else "Ihr Stromabschlag ändert sich."
            fields = inference.extract(text, self.config)
            self.assertEqual(fields["subject"], heading if subject == heading else "Stromabschlag")

    @patch("inference.request")
    def test_custom_prompt_and_fixed_response_format(self, request):
        request.return_value = {"choices": [{"message": {"content": "{}"}}]}
        for prompt in ("Keep the full sender name.\nUse German.", "  "):
            inference.extract("Synthetic receipt", dict(self.config, prompt=prompt))
            system, user = request.call_args.args[1]["messages"]
            self.assertEqual(system["content"], (prompt.strip() or inference.DEFAULT_PROMPT)
                             + "\n\n" + inference.REQUIREMENTS)
            self.assertEqual(user["content"], "Synthetic receipt")
