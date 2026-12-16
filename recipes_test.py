"""Recorder tests. Win32 and UIA are simulated. No real window, mic or input."""
import sys
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent / "src"))
import recipes as r


TARGET = dict(hwnd=100, pid=200, title="Луч  •  Тренажёр", exe="Trainer.exe")
BOX = (50, 20, 400, 200)
BLUE, GREEN = "Синяя кнопка", "Зелёная кнопка"
COMMANDS = ["Нажми " + BLUE, "Нажми " + GREEN]
ROWS = [dict(name=BLUE, role="Button", x=75, y=50), dict(name=GREEN, role="Button", x=225, y=50)]


class Labels(unittest.TestCase):
    def test_context_filter(self):
        self.assertTrue(r.allowed_target(TARGET["title"]))
        for title in ("", "Подтвердите оплату", "Enter password", "Order confirmation",
                      "Command Prompt • terminal", "Предоставление разрешений"):
            self.assertFalse(r.allowed_target(title), title)

    def test_roundtrip(self):
        steps = COMMANDS + [COMMANDS[0]]
        query = r.validate_commands(steps)
        self.assertEqual(query, ", затем ".join(steps))
        actions = r.validate_replay(steps, ROWS, BOX[2:])
        self.assertEqual(actions, r.planner.plan(query, ROWS, BOX[2:]))
        self.assertEqual([a["label"] for a in actions], [BLUE, GREEN, BLUE])
        self.assertEqual(len(r.validate_replay(COMMANDS * 4, ROWS, BOX[2:])), 8)

    def test_exclude_injection_keys_and_unknown_data(self):
        for label in [
            "Поиск затем нажми Готово", "Поиск потом нажми Готово", "Поиск, затем напиши",
            "Поиск\nОк", "Поиск\u200b", "Поиск\u202e", "Пoиск", "Синяя  кнопка", "Готово", "OK",
            "Ok", "ОК", "Подтвердить", "Удалить", "Оплатить", "Очистить", "Да", "Открыть",
            "Ввод", "Ctrl+A", "Номер 3", "Поиск: 12345", "my private field", "password",
            "Accept", "Submit", "Buy now", "Send", "вниз", "в конец", "Нажми поиск", "", None, 7,
        ]:
            with self.subTest(label=label):
                self.assertFalse(r.allowed_button(label))
                with self.assertRaises(ValueError):
                    r.validate_commands(["Нажми " + str(label)])
        for commands in [None, [], COMMANDS * 5, "Нажми Поиск", ["Напиши Поиск"], ["Нажми номер два"],
                         ["Нажми Синяя кнопка, затем Нажми Зелёная кнопка"], ["Нажми Поиск", "Нажми поиск"]]:
            with self.subTest(commands=commands), self.assertRaises(ValueError):
                r.validate_commands(commands)

    def test_fresh_label_and_role_must_match(self):
        for rows in [[], ROWS + [ROWS[0]], ROWS + [dict(ROWS[0], role="Text", name=BLUE.lower())],
                     [dict(ROWS[0], role="Edit")], [dict(ROWS[0], name=BLUE.casefold())],
                     [dict(ROWS[0], x=450)], [dict(ROWS[0], x=-1)]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                r.validate_replay([COMMANDS[0]], rows, BOX[2:])
        for name in (BLUE, GREEN, "Зеленая кнопка", "Поиск", "Справка", "Фильтры", "Назад", "Zoom In"):
            self.assertTrue(r.allowed_button(name), name)

    def test_changed_parser_fails_closed(self):
        with patch.object(r.planner, "plan", return_value=[dict(op="key", key="enter")]):
            self.assertFalse(r.allowed_button(BLUE))
            with self.assertRaises(ValueError):
                r.validate_commands(COMMANDS)


def button(name, idx, left):
    return SimpleNamespace(
        CurrentControlType=50000, CurrentIsPassword=False, CurrentIsEnabled=True,
        CurrentIsOffscreen=False, CurrentProcessId=200, CurrentName=name,
        CurrentAutomationId="demo", CurrentClassName="QPushButton",
        CachedControlType=50000, CachedIsPassword=False, CachedIsEnabled=True,
        CachedIsOffscreen=False, CachedProcessId=200, CachedName=name,
        CachedBoundingRectangle=SimpleNamespace(left=left, right=left+90, top=45, bottom=95),
        GetRuntimeId=lambda: (3, idx))


class Capture(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.gui = self.stack.enter_context(patch.object(r, "gui"))
        self.gui.IsWindow.return_value = True
        self.gui.GetAncestor.return_value = 100
        self.gui.GetForegroundWindow.return_value = 100
        self.gui.WindowFromPoint.return_value = 101
        self.gui.GetCursorPos.return_value = (125, 70)
        self.win = self.stack.enter_context(patch.object(r, "win32api"))
        self.stack.enter_context(patch.object(r, "comtypes"))
        self.validation = self.stack.enter_context(patch.object(r.desktop, "_validate", return_value=TARGET))
        self.pid = self.stack.enter_context(patch.object(r.desktop, "_pid", return_value=200))
        self.rect = self.stack.enter_context(patch.object(r.desktop, "rect", return_value=BOX))
        self.api = Mock()
        self.api.u.tagPOINT = lambda x, y: (x, y)
        self.api.u.UIA_ButtonControlTypeId = 50000
        self.blue, self.green = button(BLUE, 1, 80), button(GREEN, 2, 230)
        self.rows = [self.blue, self.green]
        self.api.a.ElementFromPoint.side_effect = lambda point: self.rows[0 if point[0] < 200 else 1]
        self.api.guard.side_effect = lambda h, p, typing: self.api.a.ElementFromPoint(p).GetRuntimeId()
        root = self.api.a.ElementFromHandle.return_value
        root.FindAllBuildCache.side_effect = lambda *a: SimpleNamespace(
            Length=len(self.rows), GetElement=lambda i: self.rows[i])
        self.stack.enter_context(patch.object(r.desktop, "_Automation", return_value=self.api))
        self.events = []
        self.rec = r.Recorder(TARGET, lambda *event: self.events.append(event))
        self.addCleanup(self.rec.stop)

    def simulate(self, samples=(0, 0x8000, 0)):
        states = iter(samples)

        def edge(vk):
            self.assertEqual(vk, r.wc.VK_LBUTTON)
            try:
                state = next(states)
            except StopIteration:
                self.rec._cancel.set()
                return 0
            return state() if callable(state) else state

        self.win.GetAsyncKeyState.side_effect = edge
        self.rec._run()
        return self.rec.stop()

    def test_two_buttons_one_click_per_gesture(self):
        def green_down():
            self.gui.GetCursorPos.return_value = (275, 70)
            return 0x8000
        self.assertEqual(self.simulate([0, 0x8000, 0x8000, 0, 0, green_down, 0]), COMMANDS)
        self.assertEqual(self.rec.count, 2)
        self.assertEqual(self.events, [("step", cmd) for cmd in COMMANDS])
        steps = self.rec.stop()
        steps.clear()
        self.assertEqual(self.rec.stop(), COMMANDS)
        with self.assertRaises(RuntimeError):
            self.rec.start()

    def test_ignore_unpaired_latched_or_outstanding_click(self):
        self.assertEqual(self.simulate([0x8000, 0, 1, 0, 0x8000]), [])

    def test_limit(self):
        self.assertEqual(self.simulate([0] + [0x8000, 0] * 12), [COMMANDS[0]] * 8)
        self.assertEqual(self.rec.count, 8)

    def test_overlay_blocks_before_accessibility(self):
        self.gui.GetAncestor.return_value = 999
        self.assertEqual(self.simulate(), [])
        self.api.a.ElementFromPoint.assert_not_called()
        self.assertEqual(self.events[0][0], "skipped")

    def test_field_excluded_before_any_caption_is_read(self):
        class Field:
            CurrentControlType = 50004

            @property
            def CurrentName(self):
                raise AssertionError("Must not read field")
        self.rows[0] = Field()
        self.assertEqual(self.simulate(), [])
        self.assertEqual(self.events[0][0], "skipped")
        self.api.a.ElementFromHandle.assert_not_called()
        self.api.guard.assert_not_called()

    def test_private_label_never_emitted(self):
        self.blue.CurrentName = "Пин-код 54321"
        self.assertEqual(self.simulate(), [])
        self.assertNotIn("54321", str(self.events))

    def test_sensitive_context_never_starts(self):
        self.validation.return_value = dict(TARGET, title="Проверка пароля")
        self.assertEqual(self.simulate(), [])
        self.win.GetAsyncKeyState.assert_not_called()
        self.assertEqual(self.events[0][0], "error")

    def test_stale_bounds(self):
        self.rect.side_effect = [BOX, (50, 20, 405, 250)]
        self.assertEqual(self.simulate(), [])
        self.assertEqual(self.events[0][0], "skipped")

    def test_untrusted_control_id(self):
        self.blue.CurrentAutomationId = "ConfirmPayment"
        self.assertEqual(self.simulate(), [])
        self.api.guard.assert_not_called()
        self.assertEqual(self.events[0][0], "skipped")

    def test_duplicate_label(self):
        self.green.CachedName = BLUE.lower()
        self.assertEqual(self.simulate(), [])
        self.assertEqual(self.events[0][0], "skipped")

    def test_runtime_identity_changed(self):
        self.api.guard.side_effect = lambda *a: (3, 99)
        self.assertEqual(self.simulate(), [])

    def test_target_identity_changed(self):
        self.pid.return_value = 666
        self.assertEqual(self.simulate(), [])
        self.win.GetAsyncKeyState.assert_not_called()
        self.assertEqual(self.events[0][0], "error")

    def test_drag(self):
        self.gui.GetCursorPos.side_effect = [(125, 70), (135, 70)]
        self.assertEqual(self.simulate(), [])
        self.assertEqual(self.events[0][0], "skipped")

    def test_no_sampling_when_unfocused(self):
        self.gui.GetForegroundWindow.return_value = 777
        self.gui.IsWindow.return_value = False
        self.assertEqual(self.simulate(), [])
        self.win.GetAsyncKeyState.assert_not_called()
        self.gui.GetCursorPos.assert_not_called()

    def test_focus_lost_during_click(self):
        def handoff():
            self.gui.GetForegroundWindow.return_value = 777
            self.gui.IsWindow.return_value = False
            return 0
        self.assertEqual(self.simulate([0, 0x8000, handoff]), [])
        self.api.guard.assert_not_called()

    def test_stop_does_not_wait_for_provider(self):
        entered, release = threading.Event(), threading.Event()
        self.win.GetAsyncKeyState.side_effect = iter([0, 0x8000, 0])

        def slow_hit(point):
            entered.set()
            release.wait(timeout=2)
            return self.blue

        self.api.a.ElementFromPoint.side_effect = slow_hit
        self.rec.start()
        try:
            self.assertTrue(entered.wait(timeout=1))
            before = time.monotonic()
            self.assertEqual(self.rec.stop(), [])
            self.assertLess(time.monotonic() - before, 0.35)
        finally:
            release.set()
            self.rec._thread.join(1)
        self.assertEqual(self.events, [])
        self.assertEqual(self.rec.count, 0)
        self.assertFalse(self.rec._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
