"""Run with python -m unittest test_chat in a fresh process."""

import os, tempfile, unittest, json, uuid
from unittest.mock import patch
from pathlib import Path

root = tempfile.TemporaryDirectory()
os.environ["VAULT"] = root.name
from app import app, db, ix
import assistant, gateway, requests
from werkzeug.test import Client


class Chat(unittest.TestCase):
    def setUp(self):
        self.user = uuid.uuid4().hex
        self.c = app.test_client()
        self.c.environ_base["HTTP_X_VAULT"] = "1"
        with app.app_context(), db():
            db().execute(
                "insert into users (name,password) values(?,?)", (self.user, "test")
            )
        with self.c.session_transaction() as session:
            session["user"] = self.user

    def add(self, text, name="study.txt", user=None):
        with app.app_context(), db():
            fid = (
                db()
                .execute(
                    "insert into files(owner,name,job,parts,state) values(?,?,?,'[]','indexed')",
                    (user or self.user, name, uuid.uuid4().hex),
                )
                .lastrowid
            )
            db().execute(
                "update files set body=? where id=?", (ix.seal(text, str(fid)), fid)
            )
            return fid

    def ask(self, q, **kw):
        return self.c.post("/api/ask", json=dict(question=q, **kw))

    def test_scope(self):
        other = self.add("hiddenword", user="somebodyelse")
        old = self.add("hiddenword")
        current = self.add("currentword")
        self.assertEqual(self.ask("hiddenword").json["refs"], [])
        for fid in (other, old):
            self.assertEqual(self.ask("summary", id=fid).status_code, 404)
        self.assertEqual(self.ask("currentword").json["refs"][0]["id"], current)
        self.c.post(f"/api/{current}/delete")
        self.assertFalse(self.ask("summary").json["refs"])

    def test_gateway(self):
        self.assertEqual(
            Client(gateway.only_downloads(app)).post("/api/ask").status_code, 404
        )
        self.assertEqual(
            app.test_client().post("/api/ask", headers={"X-Vault": "1"}).status_code,
            401,
        )

    def test_refs(self):
        self.add("Week 2 - strings\nWeek 3 - graphs and trees")
        self.add("Week 5 - graphs", "algo.txt")
        self.assertEqual(self.ask("Week 3").json["refs"][0]["line"], 2)
        self.assertFalse(self.ask("Week 10").json["refs"])
        self.assertIn("graphs", self.ask("common topics").json["answer"])
        self.assertEqual(len(self.ask("summary").json["refs"]), 3)

    def test_fallback(self):
        self.add("linear regression")
        with patch("assistant.local", side_effect=requests.ConnectionError()):
            res = self.ask("regression", semantic=True, generate=True).json
            self.assertIn("linear regression", res["answer"])

    def test_invalid_cite(self):
        self.add("linear regression")
        with patch(
            "assistant.local", return_value={"message": {"content": "Unsupported [9]"}}
        ):
            self.assertNotIn(
                "Unsupported", self.ask("regression", generate=True).json["answer"]
            )

    def test_model_adapter(self):
        self.add("linear regression")
        with patch(
            "assistant.local",
            side_effect=[
                {"embeddings": [[1, 0], [1, 0]]},
                {"message": {"content": "Linear regression [1]"}},
            ],
        ):
            self.assertIn(
                "Qwen",
                self.ask("regression", generate=True, semantic=True).json["mode"],
            )

    def test_limit(self):
        self.assertEqual(self.ask("x" * 501).status_code, 400)
        with assistant.slots, assistant.slots:
            self.assertEqual(self.ask("summary").status_code, 429)
