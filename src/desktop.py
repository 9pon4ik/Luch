"""Interaction with a single, user-selected Win32 window. No global input hooks.

Coordinates are *physical* pixels from GetWindowRect's top left. The application
must enable per-monitor DPI awareness before opening its first window (Qt 6).
"""
from __future__ import annotations

import atexit
import ctypes as C
from ctypes import wintypes as W
import os
import queue
import re
import threading
import time
import unicodedata

import comtypes
import comtypes.client
import psutil
import win32api
import win32con as wc
import win32gui as gui
import win32process
import win32security


_user = C.WinDLL("user32", use_last_error=True)
_dwm = C.WinDLL("dwmapi")
_dwm.DwmGetWindowAttribute.argtypes = [W.HWND, W.DWORD, C.c_void_p, W.DWORD]
_dwm.DwmGetWindowAttribute.restype = C.c_long

_BLOCKED = frozenset("""
cmd powershell powershell_ise pwsh windowsterminal wt openconsole conhost wsl
bash mintty wezterm-gui putty kitty alacritty tabby hyper cmder conemu conemu64
securecrt mobaxterm mobaxterm_personal ssh mstsc msrdc anydesk teamviewer
taskmgr mmc regedit regedt32 control rundll32 systemsettings secpol
credentialuibroker consent logonui winlogon lockapp securityhealthsystray
sechealthui windowsdefenderapplicationguard rstrui netplwiz useraccountcontrolsettings
keepass keepassxc bitwarden 1password nordpass dashlane enpass protonpass
lastpass roboform keeper passworddepot kasperskypasswordmanager
""".split())
_BAD_CLASS = re.compile(
    r"^(?:ConsoleWindowClass|CASCADIA_HOSTING_WINDOW_CLASS|VirtualConsoleClass"
    r"|mintty|PuTTY|Shell_TrayWnd|Progman|WorkerW|#32770|Credential Dialog Xaml Host)$", re.I)
_SENSITIVE = re.compile(
    r"парол[ьяеюи]|код подтверждения|одноразов\w* код|пин[- ]?код|секретн\w* ключ|"
    r"фраз[ау] восстановлен|приватн\w* ключ|аутентификац|уч[её]тны[ех] данн|"
    r"авторизаци[яию]|вход в (?:систему|аккаунт)|password|passphrase|pin[-_ ]?code|"
    r"\b(?:otp|pin|cvc|cvv|2fa|mfa|totp|passkey|secret|passwd|sign[- ]?in|log[- ]?in)\b|"
    r"credential|verification code|one.time code|seed phrase|recovery phrase|"
    r"secret.?key|api.?key|private.?key|credit.?card|номе[рp] карты", re.I)
_DANGER = re.compile(
    r"\b(?:администратор|administrator|powershell|cmd\.exe|терминал|terminal|"
    r"windows security|безопасность windows|редактор реестра|управление компьютером|"
    r"диспетчер задач|user account control|контроль учетных записей|bitwarden|"
    r"keepass\w*|1password|системная консоль|командная строка)\b", re.I)

KEYS = {
    "enter": wc.VK_RETURN, "esc": wc.VK_ESCAPE, "tab": wc.VK_TAB,
    "space": wc.VK_SPACE, "backspace": wc.VK_BACK,
    "left": wc.VK_LEFT, "right": wc.VK_RIGHT, "up": wc.VK_UP, "down": wc.VK_DOWN,
    "home": wc.VK_HOME, "end": wc.VK_END, "pageup": wc.VK_PRIOR, "pagedown": wc.VK_NEXT,
    **{"ctrl+" + letter: ord(letter.upper()) for letter in "acfz"},
}
_EXT = {KEYS[k] for k in ("left", "right", "up", "down", "home", "end", "pageup", "pagedown")}
_MODIFIERS = (wc.VK_MENU, wc.VK_CONTROL, wc.VK_SHIFT, wc.VK_LWIN, wc.VK_RWIN,
              wc.VK_LBUTTON, wc.VK_RBUTTON, wc.VK_MBUTTON, wc.VK_ESCAPE)


class SafetyError(RuntimeError):
    """A closed, hidden, protected, or changed target cannot receive input."""


def _pid(h):
    return win32process.GetWindowThreadProcessId(h)[1]


def _title(h):
    title = gui.GetWindowText(h).strip()
    if not title or _DANGER.search(title) or _SENSITIVE.search(title):
        raise SafetyError("Это окно защищено или не имеет заголовка.")
    return title


def _validate(h, expected=0):
    if not gui.IsWindow(h) or not gui.IsWindowVisible(h) or gui.IsIconic(h):
        raise SafetyError("Разверните выбранное окно.")
    if gui.GetAncestor(h, wc.GA_ROOT) != h or not gui.IsWindowEnabled(h):
        raise SafetyError("Окно заблокировано диалогом. Проверьте его вручную.")
    pid = _pid(h)
    if not pid or pid == os.getpid() or (expected and expected != pid):
        raise SafetyError("Выбранное окно изменилось. Выберите его заново.")
    cloak = W.DWORD()
    if _dwm.DwmGetWindowAttribute(h, 14, C.byref(cloak), C.sizeof(cloak)) == 0 and cloak.value:
        raise SafetyError("Окно скрыто на другом рабочем столе.")
    title = _title(h)
    exe = psutil.Process(pid).name()
    if (exe.casefold().removesuffix(".exe") in _BLOCKED or
            _BAD_CLASS.match(gui.GetClassName(h))):
        raise SafetyError("Управление этим приложением отключено.")
    process = win32api.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    try:
        token = win32security.OpenProcessToken(process, wc.TOKEN_QUERY)
        try:
            if win32security.GetTokenInformation(token, win32security.TokenElevation):
                raise SafetyError("Окнами с повышенными правами управлять нельзя.")
        finally:
            token.Close()
    finally:
        process.Close()
    return dict(hwnd=h, pid=pid, title=title, exe=exe)


def windows():
    """Enumerate eligible windows in Z order without accessing their contents."""
    rows = []

    def collect(h, _):
        try:
            if not (gui.GetWindowLong(h, wc.GWL_EXSTYLE) & wc.WS_EX_TOOLWINDOW):
                item = _validate(h)
                if min(rect(h)[2:]) >= 30:
                    rows.append(item)
        except Exception:
            pass  # An inaccessible, closing or protected window is ineligible.
        return True

    gui.EnumWindows(collect, None)
    return rows


def rect(hwnd):
    if not gui.IsWindow(hwnd) or gui.IsIconic(hwnd):
        raise SafetyError("Выбранное окно закрыто или свёрнуто.")
    l, t, r, b = gui.GetWindowRect(hwnd)
    return l, t, r - l, b - t


class _Automation:
    """All COM objects, including UIA elements, stay on one MTA thread."""
    def __init__(self):
        try:
            from comtypes.gen import UIAutomationClient as u
        except ImportError:
            u = comtypes.client.GetModule("UIAutomationCore.dll")
        self.u = u
        self.a = comtypes.client.CreateObject(u.CUIAutomation8, interface=u.IUIAutomation2)
        self.a.ConnectionTimeout = 800
        self.a.TransactionTimeout = 1200
        self.roles = {getattr(u, n): n[4:-13] for n in dir(u)
                      if n.startswith("UIA_") and n.endswith("ControlTypeId")}
        self.cache = self.a.CreateCacheRequest()
        self.cache.TreeScope = u.TreeScope_Element
        for field in ("Name", "ControlType", "IsOffscreen", "IsPassword",
                      "BoundingRectangle", "IsEnabled", "ProcessId"):
            self.cache.AddProperty(getattr(u, "UIA_" + field + "PropertyId"))

    def collect(self, h, bounds):
        left, top, width, height = bounds
        root = self.a.ElementFromHandle(h)
        out, seen = [], set()
        items = root.FindAllBuildCache(self.u.TreeScope_Descendants,
                                       self.a.ControlViewCondition, self.cache)
        if not items:
            return out
        deadline = time.monotonic() + 0.9
        for idx in range(min(1400, items.Length)):
            if len(out) >= 300 or time.monotonic() > deadline:
                break
            try:
                e = items.GetElement(idx)
                if (e.CachedIsOffscreen or e.CachedIsPassword or not e.CachedIsEnabled
                        or e.CachedProcessId == os.getpid()):
                    continue
                role = self.roles.get(e.CachedControlType, "Custom")
                if role in {"TitleBar", "Separator", "ToolTip"}:
                    continue
                b = e.CachedBoundingRectangle
                l, t = max(0, b.left - left), max(0, b.top - top)
                r, d = min(width, b.right - left), min(height, b.bottom - top)
                if min(r - l, d - t) < 3:
                    continue
                name = " ".join((e.CachedName or "").split())
                if _SENSITIVE.search(name) or _DANGER.search(name):
                    continue
                if not name and role in ("Edit", "Document", "ComboBox"):
                    name = "Поле ввода" if role != "Document" else "Документ"
                if not name:
                    continue
                x, y = (l + r) // 2, (t + d) // 2
                sig = (name[:160], x, y)
                if sig not in seen:
                    out.append(dict(name=sig[0], role=role, x=x, y=y, w=r-l, h=d-t))
                    seen.add(sig)
            except (OSError, ValueError, comtypes.COMError):
                continue  # Provider disappeared during enumeration.
        return out

    def guard(self, h, point, typing):
        e = (self.a.ElementFromPoint(self.u.tagPOINT(*point))
             if point is not None else self.a.GetFocusedElement())
        if not e or not e.CurrentIsEnabled or e.CurrentIsOffscreen:
            raise SafetyError("Нужный элемент неактивен. Проверьте фокус ввода.")
        role = self.roles.get(e.CurrentControlType)
        if typing and role not in ("Edit", "Document", "ComboBox"):
            raise SafetyError("Щёлкните в обычном поле ввода и повторите.")
        if e.CurrentProcessId == os.getpid():
            raise SafetyError("Помощник не управляет собственным окном.")
        # A browser can expose a virtual child from a different renderer PID.
        # Check its native ancestry instead of trusting an arbitrary PID.
        identity = tuple(e.GetRuntimeId() or ())
        for _ in range(32):
            if not e:
                break
            if e.CurrentIsPassword:
                raise SafetyError("Ввод в защищённое поле запрещён.")
            label = " ".join((e.CurrentName or "", e.CurrentAutomationId or "",
                              e.CurrentClassName or ""))
            if _SENSITIVE.search(label) or _DANGER.search(label):
                raise SafetyError("Этот элемент может содержать секретные данные.")
            native = e.CurrentNativeWindowHandle
            if native:
                if gui.GetAncestor(native, wc.GA_ROOT) != h:
                    raise SafetyError("Фокус перешёл в другое окно.")
                return identity
            e = self.a.RawViewWalker.GetParentElement(e)
        raise SafetyError("Не удалось подтвердить, что элемент в выбранном окне.")


_jobs = queue.Queue(3)
_start_lock = threading.Lock()
_thread = None


def _worker():
    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    api = None
    try:
        while True:
            job = _jobs.get()
            if job is None:
                return
            op, args, deadline, answer = job
            if time.monotonic() > deadline:
                continue
            try:
                api = api or _Automation()
                answer.put(getattr(api, op)(*args))
            except SafetyError as exc:
                answer.put(SafetyError(str(exc)))
            except Exception:
                answer.put(SafetyError("Windows не смогла проверить элемент. Попробуйте ещё раз."))
    finally:
        api = None
        comtypes.CoUninitialize()


def _request(op, *args, timeout=1.8):
    global _thread
    with _start_lock:
        if not _thread or not _thread.is_alive():
            _thread = threading.Thread(target=_worker, daemon=True, name="SelectedWindowUIA")
            _thread.start()
    answer = queue.Queue(1)
    try:
        _jobs.put_nowait((op, args, time.monotonic() + timeout, answer))
        value = answer.get(timeout=timeout)
    except (queue.Empty, queue.Full):
        raise SafetyError("Приложение не отвечает. Повторите после загрузки.") from None
    if isinstance(value, SafetyError):
        raise value
    return value


@atexit.register
def _finish():
    if _thread and _thread.is_alive():
        try:
            _jobs.put_nowait(None)
        except queue.Full:
            return
        _thread.join(0.25)


def observe(hwnd):
    pid = _validate(hwnd)["pid"]
    bounds = rect(hwnd)
    result = _request("collect", hwnd, bounds, timeout=2.8)
    _validate(hwnd, pid)
    if rect(hwnd) != bounds:
        raise SafetyError("Окно переместилось. Повторите поиск.")
    return result


class _Mouse(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD),
                ("flags", W.DWORD), ("time", W.DWORD), ("extra", C.c_size_t)]


class _Keyboard(C.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", C.c_size_t)]


class _Payload(C.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Keyboard)]


class _Input(C.Structure):
    _fields_ = [("kind", W.DWORD), ("payload", _Payload)]


class _GuiInfo(C.Structure):
    _fields_ = [("size", W.DWORD), ("flags", W.DWORD),
                ("active", W.HWND), ("focus", W.HWND), ("capture", W.HWND),
                ("menu", W.HWND), ("move", W.HWND), ("caret", W.HWND), ("caret_rect", W.RECT)]


_user.GetGUIThreadInfo.argtypes = [W.DWORD, C.POINTER(_GuiInfo)]
_user.GetGUIThreadInfo.restype = W.BOOL
_user.SendInput.argtypes = [W.UINT, C.POINTER(_Input), C.c_int]
_user.SendInput.restype = W.UINT


def _key(vk, up=False, unit=0):
    flags = (wc.KEYEVENTF_KEYUP if up else 0) | (4 if unit else 0)
    if vk in _EXT:
        flags |= wc.KEYEVENTF_EXTENDEDKEY
    return _Input(1, _Payload(key=_Keyboard(vk, unit, flags)))


def _mouse(flags, data=0):
    return _Input(0, _Payload(mouse=_Mouse(0, 0, data, flags)))


def _send(events):
    n = len(events)
    data = (_Input * n)(*events)
    if _user.SendInput(n, data, C.sizeof(_Input)) != n:
        raise SafetyError("Windows отклонила ввод. Проверьте результат вручную.")


def _check_action(action, bounds):
    if not isinstance(action, dict):
        raise ValueError("Ожидалось действие.")
    op = action.get("op")
    if op in ("click", "double"):
        x, y = action.get("x"), action.get("y")
        if not (type(x) is int and type(y) is int
                and 0 <= x < bounds[2] and 0 <= y < bounds[3]):
            raise ValueError("Координаты вне окна.")
        return op, (x, y)
    if op == "scroll":
        n = action.get("amount")
        if type(n) is not int or not 1 <= abs(n) <= 10:
            raise ValueError("Прокрутка возможна на 1–10 шагов.")
        return op, n
    if op == "type":
        text = action.get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 2000:
            raise ValueError("Введите от 1 до 2000 символов.")
        if any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in text):
            raise ValueError("Нужна одна строка без управляющих символов.")
        return op, text
    if op == "key":
        key = str(action.get("key", "")).casefold()
        if key not in KEYS:
            raise ValueError("Эта клавиша не разрешена.")
        return op, key
    raise ValueError("Действие не поддерживается.")


def _cancelled(cancelled):
    if cancelled():
        raise SafetyError("Остановлено.")


def _activate(h, cancelled):
    if gui.GetForegroundWindow() == h:
        return
    _cancelled(cancelled)
    try:
        gui.SetForegroundWindow(h)
    except Exception:
        pass
    for _ in range(25):
        _cancelled(cancelled)
        if gui.GetForegroundWindow() == h:
            return
        time.sleep(0.01)
    raise SafetyError("Щёлкните в выбранном окне и повторите команду.")


def _check_native(h):
    if h and gui.GetClassName(h).casefold().startswith(("edit", "richedit")):
        if gui.GetWindowLong(h, wc.GWL_STYLE) & wc.ES_PASSWORD:
            raise SafetyError("Доступ к полям паролей закрыт.")


def _check(h, pid, bounds, cancelled, point=None):
    _cancelled(cancelled)
    if (gui.GetForegroundWindow() != h or _pid(h) != pid or not gui.IsWindowEnabled(h)
            or gui.IsIconic(h) or rect(h) != bounds):
        raise SafetyError("Фокус или размер окна изменился. Действие остановлено.")
    _title(h)
    info = _GuiInfo(size=C.sizeof(_GuiInfo))
    if not _user.GetGUIThreadInfo(0, C.byref(info)) or info.active != h:
        raise SafetyError("Окно потеряло фокус.")
    if info.menu or info.capture or info.move or info.flags & 0x1e:
        raise SafetyError("Закройте меню и отпустите мышь.")
    if any(win32api.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFIERS):
        raise SafetyError("Отпустите клавиши и кнопки мыши.")
    if point is None:
        if not info.focus or gui.GetAncestor(info.focus, wc.GA_ROOT) != h:
            raise SafetyError("Проверьте фокус ввода.")
        _check_native(info.focus)
        return info.focus
    child = gui.WindowFromPoint(point)
    if not child or gui.GetAncestor(child, wc.GA_ROOT) != h:
        raise SafetyError("Элемент перекрыт другим окном или находится за пределами экрана.")
    _check_native(child)
    return child


def _pointer(h, pid, bounds, op, value, cancelled):
    left, top, width, height = bounds
    x, y = (width // 2, height // 2) if op == "scroll" else value
    point = (left + x, top + y)
    child = _check(h, pid, bounds, cancelled, point)
    origin = gui.GetCursorPos()
    identity = _request("guard", h, point, False)
    if _check(h, pid, bounds, cancelled, point) != child or gui.GetCursorPos() != origin:
        raise SafetyError("Элемент или указатель сместился.")
    win32api.SetCursorPos(point)
    for n in range(2 if op == "double" else 1):
        if n:
            time.sleep(0.065)
            if _request("guard", h, point, False) != identity:
                raise SafetyError("Элемент изменился после первого щелчка.")
        if _check(h, pid, bounds, cancelled, point) != child or gui.GetCursorPos() != point:
            raise SafetyError("Элемент или указатель сместился.")
        if op == "scroll":
            _send([_mouse(wc.MOUSEEVENTF_WHEEL, 120 * value)])
            return "Прокрутка вверх." if value > 0 else "Прокрутка вниз."
        _send([_mouse(wc.MOUSEEVENTF_LEFTDOWN), _mouse(wc.MOUSEEVENTF_LEFTUP)])
    return "Двойной щелчок." if op == "double" else "Щелчок."


def _keyboard(h, pid, bounds, op, value, cancelled):
    focus = _check(h, pid, bounds, cancelled)
    cursor = gui.GetCursorPos()
    if op == "key":
        vk = KEYS[value]
        events = [_key(vk), _key(vk, True)]
        if value.startswith("ctrl+"):
            events = [_key(wc.VK_CONTROL), *events, _key(wc.VK_CONTROL, True)]
        _request("guard", h, None, False)
        if _check(h, pid, bounds, cancelled) != focus:
            raise SafetyError("Фокус ввода изменился.")
        _send(events)
        return "Нажато " + value.upper() + "."
    # Keep UTF-16 surrogate pairs together. After each batch, recheck both
    # native and UI Automation focus. Never replace the user's clipboard.
    original_field = None
    for start in range(0, len(value), 24):
        utf16 = value[start:start + 24].encode("utf-16-le")
        events = []
        for i in range(0, len(utf16), 2):
            unit = utf16[i] | utf16[i + 1] << 8
            events.extend((_key(0, unit=unit), _key(0, True, unit)))
        field = _request("guard", h, None, True)
        if original_field is not None and field != original_field:
            raise SafetyError("Изменилось поле ввода. Ввод прерван.")
        original_field = field
        if _check(h, pid, bounds, cancelled) != focus or gui.GetCursorPos() != cursor:
            raise SafetyError("Фокус ввода или указатель изменился. Ввод прерван.")
        _send(events)
        if start + 24 < len(value):
            time.sleep(0.015)
    return "Ввод отправлен в выбранное поле."


_input_lock = threading.Lock()


def execute(hwnd: int, pid: int, action: dict, cancelled) -> str:
    """Execute one action after caller approval, or raise without retrying it."""
    if not _input_lock.acquire(blocking=False):
        raise SafetyError("Дождитесь окончания предыдущего действия.")
    try:
        _cancelled(cancelled)
        if type(pid) is not int or pid <= 0 or type(hwnd) is not int or hwnd <= 0:
            raise SafetyError("Выберите окно.")
        _validate(hwnd, pid)
        bounds = rect(hwnd)
        op, value = _check_action(action, bounds)
        _activate(hwnd, cancelled)
        if op in ("click", "double", "scroll"):
            return _pointer(hwnd, pid, bounds, op, value, cancelled)
        return _keyboard(hwnd, pid, bounds, op, value, cancelled)
    finally:
        _input_lock.release()
