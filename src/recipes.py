"""Explicit, single-window teaching. No hooks, keyboard capture or action execution.

The reusable record consists only of safe, named button commands. Mouse points
and UIA identities exist transiently while verifying a click on the worker.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata

import comtypes
import win32api
import win32con as wc
import win32gui as gui

import desktop
import planner


_LIMIT = 8
_CLICK = "Нажми "
_BAD = "Для обучения выбери однозначно подписанную кнопку навигации или подсказки."
_SKIP = "Шаг пропущен. Нажми одну доступную кнопку в выбранном окне."

# Reusable demonstrations have narrower permissions than a one-off command.
# Only fixed navigation/view labels are retained. This also excludes document
# names, private text, keyboard aliases, selectors and all language separators.
_CAPTIONS = frozenset(
    """назад|вперед|домой|главная|главная страница|к началу|к концу|
    предыдущая страница|следующая страница|первая страница|последняя страница|
    поиск|найти|открыть поиск|найти далее|найти следующее|найти предыдущее|
    фильтр|фильтры|показать фильтры|скрыть фильтры|сортировка|сортировать|вид|
    список|таблица|сетка|плитка|масштаб|увеличить|уменьшить|увеличить масштаб|
    уменьшить масштаб|исходный размер|во весь экран|полноэкранный режим|
    предварительный просмотр|предпросмотр|просмотр|оглавление|содержание|подробнее|
    меню|показать меню|скрыть меню|показать панель|скрыть панель|справка|помощь|
    подсказка|подсказки|о программе|о приложении|руководство|информация|сведения|
    пауза|воспроизвести|сегодня|календарь|предыдущий месяц|следующий месяц|
    back|forward|go back|go forward|home page|previous page|next page|first page|
    last page|search|find|find next|find previous|filter|filters|show filters|
    hide filters|sort|sort by|view|list|grid|zoom|zoom in|zoom out|actual size|
    fit to width|full screen|preview|contents|details|menu|show menu|hide menu|
    help|hint|tips|about|info|information|play|pause|today|calendar|previous month|
    next month""".replace("\n    ", "").split("|")
)
_COLOR = re.compile(
    r"(?:(?:синяя|зеленая|красная|желтая|первая|вторая|третья) кнопка"
    r"|(?:blue|green|red|yellow|first|second|third) button)"
)
_CONTEXT = re.compile(
    r"подтверд|безвозврат|плат[её]ж|оплат|денежн|перевод средств|заказ|покупк|"
    r"удалени|установк|отправк|войдите|подписан|банк|разрешени|доступ к|"
    r"confirm|payment|checkout|transfer funds|purchase|delete|permission|consent|"
    r"authenticate|authoriz|sign in|install|submit|approve|accept|secure|banking",
    re.I,
)


def _norm(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().replace("ё", "е").split())


def allowed_target(title: str) -> bool:
    """Additional caption policy used alongside desktop._validate during teaching."""
    return bool(isinstance(title, str) and title.strip() and not (
        _CONTEXT.search(title) or desktop._DANGER.search(title) or desktop._SENSITIVE.search(title)))


def allowed_button(name: str) -> bool:
    """Caption policy for recorder and explicit picking in the teaching UI."""
    if not isinstance(name, str) or not re.fullmatch(r"[А-Яа-яЁёA-Za-z ]{2,48}", name):
        return False
    if name != " ".join(name.split()):
        return False
    label = _norm(name)
    if label not in _CAPTIONS and not _COLOR.fullmatch(label):
        return False
    # A name such as «вверх» is interpreted as a keyboard shortcut by the parser.
    row = dict(name=name, role="Button", x=1, y=1)
    try:
        return planner.plan(_CLICK + name, [row], (3, 3)) == [
            dict(op="click", label=name, x=1, y=1)
        ]
    except ValueError:
        return False


def _labels(cmds: list[str]) -> list[str]:
    if type(cmds) is not list or not 1 <= len(cmds) <= _LIMIT:
        raise ValueError("Для записи нужно от одного до восьми нажатий.")
    names = []
    for cmd in cmds:
        if not isinstance(cmd, str) or not cmd.startswith(_CLICK) or not allowed_button(cmd[len(_CLICK):]):
            raise ValueError(_BAD)
        names.append(cmd[len(_CLICK):])
    return names


def validate_commands(cmds: list[str]) -> str:
    """Validate persisted steps before displaying or expanding a recipe."""
    names = _labels(cmds)
    unique = list(dict.fromkeys(names))
    if len(set(map(_norm, unique))) != len(unique):
        raise ValueError(_BAD)
    mock = [dict(role="Button", name=name, x=i * 10 + 5, y=5) for i, name in enumerate(unique)]
    query = ", затем ".join(cmds)
    actions = planner.plan(query, mock, (100, 10))
    expected = [dict(op="click", label=n, x=unique.index(n) * 10 + 5, y=5) for n in names]
    if actions != expected:
        raise ValueError(_BAD)
    return query


def validate_replay(cmds: list[str], items: list[dict], size: tuple[int, int]) -> list[dict]:
    """Re-resolve names on a fresh observation. Refuse aliases or role changes."""
    query = validate_commands(cmds)
    expected = []
    for name in _labels(cmds):
        matches = [r for r in items if _norm(str(r.get("name", ""))) == _norm(name)]
        if len(matches) != 1 or matches[0].get("role") != "Button" or matches[0]["name"] != name:
            raise ValueError("Кнопка исчезла, переименована или встречается несколько раз.")
        x, y = matches[0].get("x"), matches[0].get("y")
        if type(x) is not int or type(y) is not int or not (0 <= x < size[0] and 0 <= y < size[1]):
            raise ValueError("Кнопка за пределами выбранного окна.")
        expected.append(dict(op="click", label=name, x=x, y=y))
    if planner.plan(query, items, size) != expected:
        raise ValueError(_BAD)
    return expected


class _Skip(Exception):
    """A click could not be verified and must not enter the recording."""


class _Buttons:
    """Created on the recorder's COM thread. Only Button names are collected."""
    def __init__(self):
        self.api = desktop._Automation()
        a, u = self.api.a, self.api.u
        self.button_type = u.UIA_ButtonControlTypeId
        condition = a.CreatePropertyCondition(u.UIA_ControlTypePropertyId, self.button_type)
        self.buttons = a.CreateAndCondition(a.ControlViewCondition, condition)

    def hit(self, point, pid):
        e = self.api.a.ElementFromPoint(self.api.u.tagPOINT(*point))
        if (not e or e.CurrentControlType != self.button_type or e.CurrentIsPassword
                or not e.CurrentIsEnabled or e.CurrentIsOffscreen or e.CurrentProcessId != pid):
            raise _Skip
        name = e.CurrentName
        if not allowed_button(name):
            raise _Skip
        metadata = (e.CurrentAutomationId or "") + " " + (e.CurrentClassName or "")
        if (_CONTEXT.search(metadata) or desktop._SENSITIVE.search(metadata)
                or desktop._DANGER.search(metadata)):
            raise _Skip
        identity = tuple(e.GetRuntimeId() or ())
        if not identity:
            raise _Skip
        return name, identity

    def unique(self, h, pid, box, hit):
        """Check uniqueness and visibility of the exact native button in place."""
        name, identity = hit
        left, top, width, height = box
        root = self.api.a.ElementFromHandle(h)
        elements = root.FindAllBuildCache(self.api.u.TreeScope_Descendants, self.buttons, self.api.cache)
        if not elements or not 1 <= elements.Length <= 300:
            raise _Skip
        result = None
        for i in range(elements.Length):
            e = elements.GetElement(i)
            if e.CachedControlType != self.button_type or e.CachedIsPassword:
                raise _Skip
            if e.CachedIsOffscreen or not e.CachedIsEnabled:
                continue
            if _norm(e.CachedName or "") != _norm(name):
                continue
            if (result is not None or e.CachedName != name or e.CachedProcessId != pid
                    or tuple(e.GetRuntimeId() or ()) != identity):
                raise _Skip
            b = e.CachedBoundingRectangle
            if not (left <= b.left < b.right <= left + width and top <= b.top < b.bottom <= top + height):
                raise _Skip
            result = dict(name=name, role="Button", x=(b.left + b.right) // 2 - left,
                          y=(b.top + b.bottom) // 2 - top)
        if not result:
            raise _Skip
        return result


class Recorder:
    """One explicit teaching session. Create a fresh instance for each start."""
    def __init__(self, target: dict, emit):
        self._h, self._pid = target["hwnd"], target["pid"]
        if any(type(n) is not int or n <= 0 for n in (self._h, self._pid)):
            raise ValueError("Сначала выбери окно для обучения.")
        self._title = target.get("title")
        self._emit = emit
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._steps = []
        self._thread = None

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._steps)

    def start(self):
        with self._lock:
            if self._thread or self._cancel.is_set():
                raise RuntimeError("Начни новую запись.")
            self._thread = threading.Thread(target=self._run, name="LuchButtonDemo", daemon=True)
            self._thread.start()

    def stop(self) -> list[str]:
        self._cancel.set()
        t = self._thread
        if t and t is not threading.current_thread() and t.is_alive():
            t.join(timeout=0.075)
        with self._lock:
            return self._steps.copy()

    def _active(self):
        return not self._cancel.is_set() and gui.GetForegroundWindow() == self._h

    def _validate(self):
        row = desktop._validate(self._h, self._pid)
        if (row["pid"] != self._pid or row["hwnd"] != self._h or not allowed_target(row.get("title"))
                or (self._title and self._title != row["title"])):
            raise desktop.SafetyError("Окно изменилось или требует ручного подтверждения.")
        if self._title is None:
            self._title = row["title"]

    def _inside(self, point):
        if not self._active():
            raise _Skip
        child = gui.WindowFromPoint(point)
        if (not child or gui.GetAncestor(child, wc.GA_ROOT) != self._h
                or desktop._pid(child) != self._pid):
            raise _Skip

    def _begin(self, probe):
        started = time.monotonic()
        point = gui.GetCursorPos()
        self._inside(point)
        self._validate()
        box = desktop.rect(self._h)
        self._inside(point)
        hit = probe.hit(point, self._pid)
        self._inside(point)
        return started, point, box, hit

    def _finish(self, probe, press):
        started, origin, box, hit = press
        point = gui.GetCursorPos()
        if time.monotonic() - started > 1.5 or any(abs(a-b) > 5 for a, b in zip(origin, point)):
            raise _Skip
        self._inside(point)
        self._validate()
        if desktop.rect(self._h) != box or not self._active() or probe.hit(point, self._pid) != hit:
            raise _Skip
        self._inside(point)
        row = probe.unique(self._h, self._pid, box, hit)
        center = (box[0] + row["x"], box[1] + row["y"])
        self._inside(center)
        if probe.hit(center, self._pid) != hit:
            raise _Skip
        if not self._active() or probe.api.guard(self._h, center, False) != hit[1]:
            raise _Skip
        step = _CLICK + hit[0]
        validate_replay([step], [row], box[2:])
        self._inside(center)
        self._validate()
        if desktop.rect(self._h) != box or not self._active():
            raise _Skip
        with self._lock:
            if self._cancel.is_set() or len(self._steps) >= _LIMIT:
                return
            validate_commands([*self._steps, step])
            self._steps.append(step)
        if not self._cancel.is_set():
            self._emit("step", step)

    def _listen(self, probe):
        previous, press = None, None
        while not self._cancel.is_set() and self.count < _LIMIT:
            if not self._active():
                previous, press = None, None
                if not gui.IsWindow(self._h):
                    raise desktop.SafetyError("Окно закрыто.")
                self._cancel.wait(0.025)
                continue
            if desktop._pid(self._h) != self._pid:
                raise desktop.SafetyError("Окно изменилось.")
            # Only the current physical down bit is meaningful. A latched press
            # might predate this session or have happened outside the window.
            down = bool(win32api.GetAsyncKeyState(wc.VK_LBUTTON) & 0x8000)
            try:
                if previous is False and down and self._active():
                    press = self._begin(probe)
                elif previous is True and not down and press is not None and self._active():
                    self._finish(probe, press)
                    press = None
            except (_Skip, ValueError):
                press = None
                if not self._cancel.is_set():
                    self._emit("skipped", _SKIP)
            previous = down
            time.sleep(0.005)

    def _run(self):
        try:
            self._validate()
            if self._cancel.is_set():
                return
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            try:
                self._listen(_Buttons())
            finally:
                comtypes.CoUninitialize()
        except Exception:
            if not self._cancel.is_set():
                self._emit("error", "Запись остановлена. Проверь выбранное окно и начни обучение заново.")
        finally:
            self._cancel.set()
