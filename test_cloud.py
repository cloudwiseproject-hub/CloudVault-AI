import unittest, uuid
from unittest.mock import patch
import test_chat
from app import db, app
import gemini, requests


class TestCloud(unittest.TestCase):
    setUp = test_chat.Chat.setUp
    add = test_chat.Chat.add

    def payload(self):
        fid = self.add("private excerpt\npublic example")
        return dict(
            confirm=True,
            key="dummy-credential",
            model="gemini-2.5-flash",
            question="Explain",
            sources=[dict(number=2, id=fid, line=2, text="public example")],
        )

    @patch("requests.Session.post")
    def test_review(self, post):
        data = self.payload()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Answer [2]"}]}}]
        }
        response = self.c.post("/api/gemini", json=data)
        self.assertEqual(response.json["draft"], "Answer [2]")
        url = post.call_args.args[0]
        self.assertTrue(url.startswith("https://generativelanguage.googleapis.com/"))
        self.assertNotIn("dummy-credential", url)
        prompt = str(post.call_args.kwargs["json"])
        self.assertNotIn("private excerpt", prompt)
        self.assertIn("public example", prompt)
        self.assertNotIn("study.txt", prompt)
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    @patch("requests.Session.post")
    def test_denials(self, post):
        data = self.payload()

        def check(code):
            self.assertEqual(self.c.post("/api/gemini", json=data).status_code, code)

        data["confirm"] = False
        check(400)
        data["confirm"] = True
        row = data["sources"][0]
        row["text"] = "different"
        check(409)
        row["text"] = "public example"
        self.add("new")
        check(409)
        row["id"] = self.add("private excerpt\npublic example", user=uuid.uuid4().hex)
        check(404)
        post.assert_not_called()

    @patch("requests.Session.post")
    def test_failure(self, post):
        data = self.payload()
        for status in (403, 429, 500):
            post.return_value.status_code = status
            self.assertIn("error", self.c.post("/api/gemini", json=data).json)
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Wrong [1]"}]}}]
        }
        self.assertIn("error", self.c.post("/api/gemini", json=data).json)
        post.side_effect = requests.Timeout()
        self.assertIn("error", self.c.post("/api/gemini", json=data).json)

    @patch("requests.Session.get")
    @patch("requests.Session.post")
    def test_auto(self, post, get):
        data = self.payload()
        data["model"] = "auto"
        get.return_value.status_code = 200
        get.return_value.json.return_value = {
            "models": [
                {
                    "name": "models/gemini-2.5-flash-lite",
                    "supportedGenerationMethods": ["generateContent"],
                }
            ]
        }
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Answer [2]"}]}}]
        }
        self.assertEqual(
            self.c.post("/api/gemini", json=data).json["model"], "gemini-2.5-flash-lite"
        )
        self.assertNotIn("public example", str(get.call_args))
