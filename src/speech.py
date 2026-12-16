"""Локальная речь для Windows. Вход Vosk, выход SAPI. Без файлов с аудио."""
from __future__ import annotations

import ctypes
import json
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable, NamedTuple


def _load_model(vosk, path: Path):
    # Vosk 0.3.41 uses UTF-8 in the Python wrapper, but the Windows DLL
    # opens files in the local ANSI code page. Prefer ASCII when possible.
    name = str(path.resolve())
    if not name.isascii():
        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(name, buf, len(buf))
        if 0 < size < len(buf) and buf.value.isascii():
            name = buf.value
    if name.isascii() or ctypes.windll.kernel32.GetACP() == 65001:
        return vosk.Model(name)
    encoded = name.encode("mbcs", errors="strict")
    if encoded.decode("mbcs") != name:
        raise ValueError("The model folder cannot be addressed in the Windows code page")
    # Keep the normal Vosk destructor, overriding only the path encoding.
    class AnsiModel(vosk.Model):
        def __init__(self):
            self._handle = vosk._c.vosk_model_new(encoded)
            if self._handle == vosk._ffi.NULL:
                raise OSError("Vosk failed to load the local model")

    return AnsiModel()


def _russian_voice():
    from win32com.client.dynamic import Dispatch
    voice = Dispatch("SAPI.SpVoice")
    voices = voice.GetVoices("Language=419")
    if not voices.Count:
        raise LookupError("В Windows не найден русский голос. Добавьте голос «Ирина».")
    voice.Voice = voices.Item(0)
    return voice


class _Turn(NamedTuple):
    """Immutable audio routing tag. A queued block may never change routes."""
    speech: threading.Event | None = None
    text: str = ""
    listen_at: float = 0.0


class _Interrupt:
    """Only these two controls can leave the restricted playback recognizer."""
    _commands = {"луч стоп": "стоп", "луч пауза": "пауза"}
    # Competing words matter: a grammar with just two phrases tends to
    # hallucinate them when the microphone picks up unrelated speech.
    _decoys = (
        "[unk]", "лучше стоп", "лучше пауза", "ключ стоп", "ключ пауза",
        "случай стоп", "случай пауза", "луч солнца", "луч света", "луч сто",
        "луч паутина", "луч смотрит", "лучший", "лучшие", "лучик", "луча",
        "лучом", "лучи", "лук", "включи", "остановись", "пожалуйста",
        "запуск", "открой", "блокнот",
    )

    def __init__(self, model, rate, spoken):
        import vosk
        words = re.findall("[а-яё]+", spoken.lower())
        # If the output quotes a control, suppress that particular control
        # for this utterance. Do not rely on exact punctuation or spacing.
        self.allowed = {phrase: command for phrase, command in self._commands.items()
                        if not ("луч" in words and command in words)}
        known = [w for w in dict.fromkeys(words) if model.vosk_model_find_word(w) >= 0]
        grammar = [*self._commands, *self._decoys, *known]
        self.rec = vosk.KaldiRecognizer(model, rate, json.dumps(grammar, ensure_ascii=False))
        self.rec.SetWords(True)
        self.rate = rate
        self.candidate = None
        self.stable = 0

    def feed(self, raw):
        if not self.allowed:
            return None
        if self.rec.AcceptWaveform(raw):
            self.candidate = None
            result = json.loads(self.rec.Result())
            words = result.get("result", [])
            if len(words) >= 2 and all(w["conf"] >= .85 for w in words[-2:]):
                return self.allowed.get(" ".join(w["word"] for w in words[-2:]))
            return None
        # During overlapping speech there may never be endpoint silence.
        # Require the same pair to persist across multiple decoder updates.
        phrase = json.loads(self.rec.PartialResult()).get("partial", "")
        control = self.allowed.get(" ".join(phrase.split()[-2:]))
        if self.candidate != control:
            self.candidate, self.stable = control, 0
        elif control:
            self.stable += len(raw) // 2
            if self.stable >= self.rate * .32:
                return control
        return None


class Voice:
    """All public calls are nonblocking except bounded shutdown in close().

    The callback can run on a worker thread. Use a queued Qt signal for UI.
    Each start() is an explicit opt-in. stop() discards uncommitted audio.
    During playback only the two interruption phrases are decoded. Normal
    commands get a fresh recognizer state after the playback tail has faded.
    """

    def __init__(self, model_path: str, emit: Callable[[str, str], None]):
        self._path = Path(model_path)
        self._emit = emit
        self._lock = threading.RLock()
        self._input_lock = threading.Lock()
        self._output_lock = threading.Lock()
        self._closed = False
        self._session = None
        self._turn = _Turn()
        self._model = None
        self._workers = set()

    def _spawn(self, func, *args):
        def run():
            try:
                func(*args)
            finally:
                with self._lock:
                    self._workers.discard(threading.current_thread())

        worker = threading.Thread(target=run, daemon=True, name=func.__name__)
        self._workers.add(worker)
        worker.start()

    def start(self):
        with self._lock:
            if self._closed or self._session is not None:
                return
            self._session = threading.Event()
            self._spawn(self._capture, self._session)

    def stop(self):
        with self._lock:
            if self._session is not None:
                self._session.set()
                self._session = None
                if not self._closed:
                    self._emit("stopped", "")

    def speak(self, text: str):
        text = " ".join(text.split())
        with self._lock:
            if self._closed or not text:
                return
            self.silence()
            self._turn = _Turn(threading.Event(), text)
            self._spawn(self._play, self._turn.speech, text)

    def silence(self):
        with self._lock:
            if self._turn.speech is not None:
                self._turn.speech.set()

    def close(self):
        with self._lock:
            self._closed = True
            self.stop()
            self.silence()
            workers = list(self._workers)
        end = time.monotonic() + 0.4
        for worker in workers:
            if worker is not threading.current_thread():
                worker.join(max(0.0, end - time.monotonic()))

    def _capture(self, cancelled):
        # A quick toggle can overlap shutdown. Never open two devices at once.
        with self._input_lock:
            if cancelled.is_set():
                return
            error = "Не удалось загрузить модель речи. Проверьте папку model-ru и путь к ней."
            try:
                with self._lock:
                    if cancelled.is_set():
                        return
                    self._emit("status", "Загружаю модель речи…" if self._model is None
                               else "Подключаю микрофон…")
                if not (self._path / "am" / "final.mdl").is_file():
                    raise FileNotFoundError
                import vosk
                if self._model is None:
                    vosk.SetLogLevel(-1)
                    self._model = _load_model(vosk, self._path)
                if cancelled.is_set():
                    return
                error = "Нет доступа к микрофону. Проверьте устройство ввода и разрешения Windows."
                import sounddevice as sd
                device = sd.query_devices(kind="input")
                if cancelled.is_set():
                    return
                rate = int(device["default_samplerate"])
                if rate < 16000:
                    rate = 16000
                recognizer = vosk.KaldiRecognizer(self._model, rate)
                frames = queue.Queue(maxsize=24)
                lost = threading.Event()

                def feed(indata, count, timing, status):
                    if cancelled.is_set():
                        raise sd.CallbackAbort
                    turn = self._turn
                    if time.monotonic() < turn.listen_at or (
                            turn.speech is not None and turn.speech.is_set()):
                        return
                    if status.input_overflow:
                        lost.set()
                        raise sd.CallbackAbort
                    try:
                        frames.put_nowait((turn, bytes(indata)))
                    except queue.Full:
                        lost.set()
                        raise sd.CallbackAbort

                if cancelled.is_set():
                    return
                with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16",
                                       blocksize=rate // 16, callback=feed) as stream:
                    with self._lock:
                        if cancelled.is_set():
                            return
                        self._emit("status", "Слушаю")
                    error = "Звук прервался. Включите микрофон ещё раз."
                    self._decode(recognizer, rate, stream, frames, lost, cancelled)
            except Exception:
                with self._lock:
                    if not cancelled.is_set():
                        self.stop()
                        self._emit("error", error)

    def _decode(self, recognizer, rate, stream, frames, lost, cancelled):
        last = ""
        previous = None
        interrupt = None
        while not cancelled.is_set():
            if lost.is_set():
                raise BufferError
            try:
                turn, raw = frames.get(timeout=0.07)
            except queue.Empty:
                if not stream.active:
                    raise OSError
                continue
            if turn is not self._turn or cancelled.is_set():
                continue
            if turn is not previous:
                if previous is not None:
                    recognizer.Reset()
                previous, last = turn, ""
                interrupt = (_Interrupt(self._model, rate, turn.text)
                             if turn.speech is not None else None)
            if interrupt is not None:
                control = interrupt.feed(raw)
                if control:
                    with self._lock:
                        if (turn is self._turn and not turn.speech.is_set()
                                and not lost.is_set() and not cancelled.is_set()):
                            turn.speech.set()
                            if control == "стоп":
                                self._emit("final", "стоп")
                            else:
                                self._emit("status", "Слушаю")
                continue
            final = recognizer.AcceptWaveform(raw)
            if final:
                value = json.loads(recognizer.Result()).get("text", "").strip()
            else:
                value = json.loads(recognizer.PartialResult()).get("partial", "").strip()
            with self._lock:
                if turn is not self._turn or lost.is_set() or cancelled.is_set():
                    continue
                if final:
                    if value:
                        self._emit("final", value)
                    elif last:
                        self._emit("partial", "")
                    last = ""
                elif last != value:
                    self._emit("partial", value)
                    last = value

    def _play(self, cancel, text):
        with self._output_lock:
            error = ""
            try:
                if cancel.is_set():
                    return
                import pythoncom
                pythoncom.CoInitialize()
                voice = None
                try:
                    voice = _russian_voice()
                    with self._lock:
                        if cancel.is_set():
                            return
                        self._emit("speaking", text)
                    # Async + purge prior stream + plain text (never interpret XML).
                    voice.Speak(text, 1 | 2 | 16)
                    while not voice.WaitUntilDone(35):
                        if cancel.is_set():
                            voice.Speak("", 1 | 2 | 16)
                            break
                finally:
                    del voice
                    pythoncom.CoUninitialize()
            except LookupError as exc:
                error = str(exc)
            except Exception:
                error = "Озвучка недоступна. Проверьте звук и русский голос в Windows."
            finally:
                with self._lock:
                    if self._turn.speech is cancel:
                        self._turn = _Turn(listen_at=time.monotonic() + 0.4)
                        if not self._closed:
                            if error and not cancel.is_set():
                                self._emit("error", error)
                            self._emit("done", "")
