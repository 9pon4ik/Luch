"""Tests for the text-only bridges. Default suite runs without provider calls.

Use --local for one live query through the local model, --codex for one
synthetic query to OpenAI using the user's existing, authorized CLI login.
"""
from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock
import psutil

sys.path.insert(0, str(Path(__file__).parent / "src"))
import bridges

OPTIONS = {opt for opt in ("--local", "--codex") if opt in sys.argv}
sys.argv[:] = [s for s in sys.argv if s not in OPTIONS]
QUESTION = "Сколько будет 13 + 29? Напиши только полученное число."


class Fixture(http.server.BaseHTTPRequestHandler):
    """Local chat completion fixture, never stores request headers or secrets."""
    def log_message(self, *args):
        pass

    def send(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        self.send({"data": [{"id": "test-model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/chat/completions":
            self.send({})
            return
        self.server.calls.append(body)
        msg = {"id": "chatcmpl-demo", "object": "chat.completion", "created": 1234567890,
               "model": "test-model", "choices": [{"index": 0, "message": {
                   "role": "assistant", "content": "42"}, "finish_reason": "stop"}],
               "usage": {"prompt_tokens": 12, "completion_tokens": 1, "total_tokens": 13}}
        if not body.get("stream"):
            self.send(msg)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        msg["object"] = "chat.completion.chunk"
        msg["choices"][0]["delta"] = msg["choices"][0].pop("message")
        self.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\ndata: [DONE]\n\n")


class Bridges(unittest.TestCase):
    def test_detect_does_not_start_services(self):
        with mock.patch("bridges.subprocess.Popen", side_effect=AssertionError):
            notes = bridges.status()
        self.assertEqual(set(notes), {"codex", "hermes"})
        self.assertTrue(all(isinstance(v, str) and len(v) < 70 for v in notes.values()))

    def test_input_validation_before_start(self):
        e = threading.Event()
        with mock.patch("bridges.subprocess.Popen", side_effect=AssertionError):
            for provider, prompt in [("invalid", "test"), ("codex", " "), ("hermes", "a" * 4001),
                                     ("codex", "a\x00b"), ("codex", "sk-" + "A" * 60),
                                     ("codex", "Authorization: Bearer " + "X" * 50)]:
                with self.assertRaises(ValueError):
                    bridges.ask(provider, prompt, e)
            e.set()
            with self.assertRaisesRegex(ValueError, "отменён"):
                bridges.ask("codex", QUESTION, e)

    def test_prompt_only_on_stdin(self):
        prompt = "--resume -C C:\\ user says $(1+2) & %USERNAME%\nПривет!"
        with mock.patch("bridges._codex", return_value=Path("codex.exe")), \
                mock.patch("bridges._run", return_value="42") as called:
            self.assertEqual(bridges.ask("codex", prompt, threading.Event()), "42")
        _, args, data, _, _ = called.call_args.args
        self.assertEqual(data.decode(), prompt)
        self.assertEqual(args[-1], "-")
        self.assertNotIn(prompt, " ".join(args))
        for flag in ("--ephemeral", "--ignore-user-config", "--strict-config", "read-only",
                     "shell_tool", "unified_exec", "code_mode_host", "plugins", "memories"):
            self.assertIn(flag, args)
        self.assertNotIn("--trust", args)

    def test_reject_tool_invocations(self):
        for kind in ("command_execution", "file_change", "mcp_tool_call", "web_search"):
            with self.assertRaisesRegex(ValueError, "инструмент"):
                bridges._line("codex", json.dumps({
                    "type": "item.started", "item": {"type": kind}}).encode())
        self.assertIsNone(bridges._line("codex",
            b'{"type":"item.completed","item":{"type":"error","severity":"warning"}}'))

    def test_does_not_pass_env_or_eval_input(self):
        code = ("import os,json,sys; assert not os.getenv('SYNTHETIC_API_KEY'); "
                "print(json.dumps({'answer':sys.stdin.buffer.read().decode()}))")
        data = "тест && test | %PATH% \n%USERNAME%"
        with mock.patch.dict(os.environ, SYNTHETIC_API_KEY="fixture-value"):
            result = bridges._run("hermes", [sys.executable, "-I", "-B", "-c", code],
                                  data.encode(), threading.Event(), 10)
        self.assertEqual(result, data)

    def test_timeout(self):
        with self.assertRaisesRegex(ValueError, "время"):
            bridges._run("hermes", [sys.executable, "-I", "-B", "-c", "import time;time.sleep(30)"],
                         b"fixture", threading.Event(), 0.4)

    def test_cancel_closes_worker_and_child(self):
        code = ("import json,time,subprocess,sys,os; "
                "p=subprocess.Popen([sys.executable,'-I','-B','-c','import time;time.sleep(40)']); "
                "print(json.dumps([os.getpid(),p.pid]),flush=True);time.sleep(40)")
        e, pids = threading.Event(), []

        def capture(_, line):
            pids.extend(json.loads(line))
            e.set()

        with mock.patch("bridges._line", side_effect=capture), self.assertRaisesRegex(ValueError, "отменён"):
            bridges._run("hermes", [sys.executable, "-I", "-B", "-c", code], b"test", e, 10)
        self.assertEqual(len(pids), 2)
        for _ in range(50):
            if not any(map(psutil.pid_exists, pids)):
                break
            time.sleep(.025)
        self.assertFalse(any(map(psutil.pid_exists, pids)))

    def test_local_worker_no_tools_or_history(self):
        executable = bridges._hermes()
        if not executable:
            self.skipTest("Hermes-Qwen not installed")
        with http.server.HTTPServer(("127.0.0.1", 0), Fixture) as server:
            server.calls = []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            args = [str(executable), "-I", "-B", "-X", "utf8", "-c", bridges._HERMES_WORKER]
            req = {"url": "http://127.0.0.1:" + str(server.server_address[1]),
                   "question": QUESTION, "key": "fixture-local-key", "model": "test-model",
                   "context": 6144, "rules": bridges._ADVICE}
            try:
                result = bridges._run("hermes", args, json.dumps(req).encode(), threading.Event(), 45)
            finally:
                server.shutdown()
                thread.join(2)
            self.assertEqual(result, "42")
            self.assertEqual(len(server.calls), 1)
            body = server.calls[0]
            self.assertFalse(body.get("tools"))
            self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
            self.assertEqual(body["messages"][-1]["content"], QUESTION)
            self.assertNotIn("fixture-local-key", str(body))

    @unittest.skipUnless("--local" in OPTIONS, "live local model not requested")
    def test_live_hermes(self):
        import brain
        b = brain.Brain("2B")
        try:
            self.assertIn("42", bridges.ask("hermes", QUESTION, threading.Event(), brain=b))
        finally:
            b.stop()

    @unittest.skipUnless("--codex" in OPTIONS, "live provider not requested")
    def test_live_codex(self):
        self.assertIn("42", bridges.ask("codex", QUESTION, threading.Event()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
