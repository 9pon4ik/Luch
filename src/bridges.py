"""One question, one fresh text answer. Called only after explicit UI consent.

No transcript, files, captions, screenshots or shell syntax enter this API. The
official CLI owns its authentication. Hermes runs under an empty temporary home
using the local server already managed by Луч, never the active Hermes profile.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import tempfile
import threading
import time

import psutil
import win32api
import win32con
import win32job


_CODEX_FAMILY = "OpenAI.Codex_2p2nqsd0c76g0"
_LIMIT = 4000
_ADVICE = ("Ты текстовый консультант. Отвечай кратко на языке вопроса. "
           "Поясняй решение словами или приводи пример кода. Не вызывай инструменты, "
           "не открывай ссылки, не читай и не меняй файлы, не делегируй задачи. "
           "Действия на компьютере недоступны. Не утверждай, что что-либо выполнил.")


def _codex():
    """Find the Store package by family even when launched outside the Codex app."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    count, size = wintypes.UINT(), wintypes.UINT()
    get_names = kernel.GetPackagesByPackageFamily
    get_path = kernel.GetPackagePathByFullName
    byref = ctypes.byref
    if get_names(_CODEX_FAMILY, byref(count), None, byref(size), None) != 122:
        return None
    names = (wintypes.LPWSTR * count.value)()
    backing = ctypes.create_unicode_buffer(size.value)
    if get_names(_CODEX_FAMILY, byref(count), names, byref(size), backing):
        return None
    for name in names:
        if not name or not name.startswith("OpenAI.Codex_"):
            continue
        size = wintypes.UINT()
        if get_path(name, byref(size), None) != 122:
            continue
        buffer = ctypes.create_unicode_buffer(size.value)
        if not get_path(name, byref(size), buffer):
            exe = Path(buffer.value) / "app" / "resources" / "codex.exe"
            if exe.is_file():
                return exe
    return None


def _hermes():
    """Use the interpreter selected by Hermes-Qwen's launcher, never its shell."""
    launcher = Path.home() / "OneDrive" / "Desktop" / "Hermes-Qwen" / "src" / "start.cmd"
    if not launcher.is_file():
        return None
    root = Path(os.environ["LOCALAPPDATA"]) / "hermes" / "installs"
    match = re.search(r"%BASE%\\([a-f0-9]+)\\environments\\([a-f0-9]+)\\venv\\Scripts\\python\.exe",
                      launcher.read_text(encoding="utf-8", errors="ignore")[:16384], re.I)
    candidates = []
    if match:
        candidates.append(root / match[1] / "environments" / match[2])
    candidates.extend(root.glob("*/environments/*"))
    for env in candidates:
        exe = env / "venv" / "Scripts" / "python.exe"
        src = env / "workspace"
        if (exe.is_file() and (src / "run_agent.py").is_file()
                and (src / "hermes_cli" / "main.py").is_file() and not (src / ".env").exists()):
            return exe
    return None


def status():
    """Presence only. Do not start a child, contact a provider or read login data."""
    found = {}
    for name, detect, label in (("codex", _codex, "Codex CLI"), ("hermes", _hermes, "Hermes-Qwen")):
        try:
            ok = bool(detect())
        except (OSError, KeyError, AttributeError):
            ok = False
        found[name] = (label + (" · OpenAI" if name == "codex" else " · локально")) if ok else label + " не найден"
    return found


def _environment(work, hermes):
    keep = ("SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PROGRAMFILES PROGRAMFILES(X86) "
            "PROGRAMDATA PROGRAMW6432 COMMONPROGRAMFILES NUMBER_OF_PROCESSORS "
            "PROCESSOR_ARCHITECTURE PROCESSOR_IDENTIFIER HOMEDRIVE HOMEPATH "
            "LOCALAPPDATA APPDATA USERPROFILE USERNAME USERDOMAIN").split()
    env = {k: os.environ[k] for k in keep if k in os.environ}
    system = Path(os.environ["SYSTEMROOT"])
    env.update(TEMP=str(work), TMP=str(work), PATH=os.pathsep.join(map(str, (
        system / "System32", system, system / "System32" / "WindowsPowerShell" / "v1.0"))))
    if hermes:
        env.update(HERMES_HOME=str(work / "profile"), HERMES_NO_UPDATE_CHECK="1",
                   HOME=str(work), USERPROFILE=str(work), APPDATA=str(work / "app"),
                   LOCALAPPDATA=str(work / "local"), HOMEDRIVE=work.drive, HOMEPATH=str(work)[2:],
                   HF_HUB_OFFLINE="1", NO_PROXY="127.0.0.1,localhost", TERMINAL_CWD=str(work))
    return env


def _codex_args(exe):
    args = [str(exe), "--no-daemon", "--ask-for-approval", "never", "exec",
            "--strict-config", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
            "--sandbox", "read-only", "--json", "--color", "never"]
    # Omit shell access, plugins, web search, hooks, user configuration, project
    # instructions, skill catalog and previous sessions. Fail on unknown options.
    for flag in ("apps browser_use browser_use_external code_mode_host computer_use hooks "
                 "image_generation memories multi_agent multi_agent_v2 plugins shell_tool "
                 "unified_exec view_image workspace_dependencies goals").split():
        args.extend(("--disable", flag))
    for setting in ("skills.include_instructions=false", "skills.bundled.enabled=false",
                    "memories.use_memories=false", "memories.generate_memories=false",
                    "project_doc_max_bytes=0", 'web_search="disabled"', "analytics.enabled=false",
                    'history.persistence="none"', 'model_reasoning_effort="low"',
                    'agents.max_depth=0', 'agents.max_threads=1',
                    "developer_instructions=" + json.dumps(_ADVICE, ensure_ascii=False)):
        args.extend(("-c", setting))
    return [*args, "-"]


# This constant is passed to the existing Hermes interpreter. All variable
# content (including the short-lived, local-only server key) travels via stdin.
_HERMES_WORKER = r"""
import contextlib, io, json, os, sys
from pathlib import Path
from urllib.parse import urlsplit

def run(req):
    url = req["url"]
    addr = urlsplit(url)
    if not addr.port or url != "http://127.0.0.1:" + str(addr.port):
        raise ValueError()
    source = Path(sys.executable).resolve().parents[2] / "workspace"
    if (source / ".env").exists():
        raise ValueError()
    def local_only(event, args):
        # asyncio on Windows implements socketpair with its own loopback port.
        if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
            raise PermissionError()
        if event == "socket.getaddrinfo" and args[0] not in ("127.0.0.1", b"127.0.0.1"):
            raise PermissionError()
        if event in {"subprocess.Popen", "os.system", "os.startfile", "_winapi.CreateProcess"}:
            raise PermissionError()
    sys.addaudithook(local_only)
    sys.path.insert(0, str(source))
    # Hermes permits an explicitly declared short local window for lmstudio.
    # This file lives only inside the private temporary profile for one question.
    home = Path(os.environ["HERMES_HOME"])
    home.mkdir(exist_ok=True)
    home.joinpath("config.yaml").write_text(json.dumps({"model":{
        "provider":"lmstudio","default":req["model"],"base_url":url+"/v1",
        "api_mode":"chat_completions","context_length":req["context"]}}),encoding="utf-8")
    from run_agent import AIAgent
    from hermes_constants import get_hermes_home
    if get_hermes_home().resolve() != Path(os.environ["HERMES_HOME"]).resolve():
        raise RuntimeError()
    endpoint = url + "/v1"
    agent = AIAgent(provider="lmstudio", api_mode="chat_completions", model=req["model"],
            api_key=req["key"], base_url=endpoint, enabled_toolsets=[], max_iterations=1,
            max_tokens=780, quiet_mode=True, skip_context_files=True, skip_memory=True,
            skip_background_review=True, save_trajectories=False, load_soul_identity=False,
            fallback_model=None, checkpoints_enabled=False, run_budget_seconds=100,
            reasoning_config={"enabled":False}, ephemeral_system_prompt=req["rules"])
    try:
        if agent.tools or agent.model != req["model"] or agent.base_url.rstrip("/") != endpoint:
            raise RuntimeError()
        answer = agent.run_conversation(req["question"], conversation_history=[])
        text = str(answer.get("final_response") or "").strip()
        if not answer.get("completed") or not text or agent.tools or req["key"] in text:
            raise RuntimeError()
        return text
    finally:
        agent.close()

try:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        reply = run(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    print(json.dumps({"answer":reply[:16000]}, ensure_ascii=True), flush=True)
except Exception as exc:
    print(json.dumps({"failed":type(exc).__name__}), flush=True)
    sys.exit(1)
"""


def _stop(cancel):
    if cancel.is_set():
        raise ValueError("Запрос отменён.")


def _line(kind, line):
    try:
        event = json.loads(line.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise ValueError("Получен некорректный ответ помощника.") from None
    if not isinstance(event, dict):
        raise ValueError("Получен некорректный ответ помощника.")
    if kind == "hermes":
        return event.get("answer")
    if event.get("type") in {"item.started", "item.updated", "item.completed"}:
        item = event.get("item") or {}
        if not isinstance(item, dict):
            raise ValueError("Codex вернул неизвестный формат.")
        if item.get("type") == "error":
            # Disabling the optional Code Mode host emits a startup warning.
            if item.get("severity") == "warning":
                return None
            raise ValueError("Ошибка Codex. Проверь вход в ChatGPT и доступные лимиты.")
        if item.get("type") not in {"agent_message", "reasoning", "todo_list", "plan_update"}:
            raise ValueError("Codex запросил инструмент. В этом режиме доступны только ответы текстом.")
        if event["type"] == "item.completed" and item["type"] == "agent_message":
            return item.get("text")


def _run(kind, args, data, cancel, limit):
    """Create suspended, put in kill-on-close job, then resume. No shell."""
    _stop(cancel)
    with tempfile.TemporaryDirectory(prefix="luch-", ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        job = win32job.CreateJobObject(None, "Luch-Bridge-" + secrets.token_hex(16))
        proc = None
        attached = False
        results = queue.Queue()
        try:
            info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
            proc = subprocess.Popen(args, cwd=work, env=_environment(work, kind == "hermes"),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    shell=False, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW | 0x4)
            handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                                          False, proc.pid)
            try:
                win32job.AssignProcessToJobObject(job, handle)
                attached = True
            finally:
                handle.Close()
            _stop(cancel)
            psutil.Process(proc.pid).resume()

            def communicate():
                try:
                    with proc.stdin:
                        proc.stdin.write(data)
                    with proc.stdout:
                        while True:
                            line = proc.stdout.readline(256 * 1024)
                            if not line:
                                break
                            results.put(line)
                except (OSError, ValueError):
                    pass
                finally:
                    results.put(None)

            io_thread = threading.Thread(target=communicate, daemon=True)
            io_thread.start()
            deadline = time.monotonic() + limit
            answer = ""
            while True:
                _stop(cancel)
                if time.monotonic() >= deadline:
                    raise ValueError("Истекло время ожидания. Попробуй более короткий вопрос.")
                try:
                    line = results.get(timeout=0.07)
                except queue.Empty:
                    continue
                if line is None:
                    break
                text = _line(kind, line)
                if isinstance(text, str) and text.strip():
                    answer = text.strip()[:16000]
            _stop(cancel)
            if proc.wait(timeout=2) or not answer:
                if kind == "codex":
                    raise ValueError("Нет ответа Codex. Проверь вход в ChatGPT, сеть и доступные лимиты.")
                raise ValueError("Hermes не дал ответа. Проверь локальную модель и установку Hermes-Qwen.")
            return answer
        finally:
            job.Close()
            if proc is not None:
                if not attached and proc.poll() is None:
                    proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                for pipe in (proc.stdin, proc.stdout):
                    if pipe and not pipe.closed:
                        try:
                            pipe.close()
                        except OSError:
                            pass


def _local(exe, text, cancel, engine):
    import brain as local
    own = engine is None
    engine = engine if engine is not None else local.Brain()
    deadline = time.monotonic() + 85
    while not engine.gate.acquire(timeout=.1):
        _stop(cancel)
        if time.monotonic() > deadline:
            raise ValueError("Локальная модель занята. Повтори запрос позже.")
    try:
        _stop(cancel)
        engine._start(cancel)
        _stop(cancel)
        if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", engine.url):
            raise ValueError("Hermes доступен только на этом компьютере.")
        weights = local.MODELS[engine.model][0]
        if not engine.proc or engine.proc.poll() is not None:
            raise ValueError("Локальная модель остановлена.")
        args = engine.proc.args
        if "-c" not in args or args.index("-c") + 1 == len(args):
            raise ValueError("Невозможно определить размер контекста модели.")
        context = int(args[args.index("-c") + 1])
        payload = dict(question=text, key=engine.key, url=engine.url, model=weights.name,
                       context=context, rules=_ADVICE)
        return _run("hermes", [str(exe), "-I", "-B", "-X", "utf8", "-c", _HERMES_WORKER],
                    json.dumps(payload, ensure_ascii=False).encode(), cancel, 130)
    finally:
        engine.touched = time.monotonic()
        if own:
            engine.stop()
        engine.gate.release()


def ask(provider: str, text: str, cancel: threading.Event, *, brain=None) -> str:
    """Caller must show the exact text and ask for confirmation before invoking."""
    if provider not in ("codex", "hermes"):
        raise ValueError("Выбери Codex или Hermes.")
    if not isinstance(text, str) or not text.strip() or len(text) > _LIMIT or "\x00" in text:
        raise ValueError("Введите текст вопроса до 4000 символов.")
    if re.search(r"(?i)\b(?:sk-[\w-]{20,}|bearer\s+[\w.~-]{20,}|eyJ[\w-]{8,}\.[\w-]+\.[\w-]+)", text):
        raise ValueError("В тексте возможен ключ доступа. Удали его перед отправкой.")
    _stop(cancel)
    try:
        if provider == "codex":
            exe = _codex()
            if not exe:
                raise ValueError("Не найден Codex CLI из приложения ChatGPT для Windows.")
            return _run(provider, _codex_args(exe), text.encode("utf-8"), cancel, 120)
        exe = _hermes()
        if not exe:
            raise ValueError("Не найдено изолированное окружение Hermes-Qwen.")
        return _local(exe, text, cancel, brain)
    except InterruptedError:
        raise ValueError("Запрос отменён.") from None
    except (OSError, psutil.Error, subprocess.SubprocessError, win32api.error):
        raise ValueError("Не удалось запустить помощника. Проверь установку.") from None
