"""Offline tests for spoken interruption. No physical input or output."""
from array import array
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

import sounddevice as sd
import vosk
from win32com.client.dynamic import Dispatch

HERE = Path(__file__).parent.resolve()
sys.path.insert(0, str(HERE / "src"))
import speech


_original_voice = speech._russian_voice


def synth(text, rate=16000):
    """Render a real SAPI voice into RAM, never the default audio device."""
    voice = _original_voice()
    stream = Dispatch("SAPI.SpMemoryStream")
    fmt = stream.Format
    fmt.Type = {16000: 18, 44100: 34, 48000: 38}[rate]
    stream.Format = fmt
    voice.AudioOutputStream = stream
    voice.Speak(text, 16)
    return bytes(stream.GetData())


def overlap(phrase, reply):
    """Quiet echo from the assistant mixed with a stronger command."""
    words = array("h", phrase + bytes(16000))
    background = array("h", reply)
    return array("h", (int(.84 * a + .04 * b) for a, b in zip(words, background))).tobytes()


def wait(predicate, seconds=8):
    end = time.monotonic() + seconds
    while not predicate() and time.monotonic() < end:
        time.sleep(.01)
    assert predicate(), events


class Mic:
    active = False

    def __init__(self, *, samplerate, channels, blocksize, dtype, callback):
        assert samplerate == 16000 and channels == 1 and dtype == "int16"
        self.size = blocksize * 2
        self.callback = callback

    def __enter__(self):
        mics.append(self)
        self.active = True
        return self

    def __exit__(self, *args):
        self.active = False

    def send(self, raw):
        for i in range(0, len(raw), self.size):
            assert self.active
            chunk = raw[i:i + self.size]
            self.callback(chunk, len(chunk) // 2, None, SimpleNamespace(input_overflow=False))
            time.sleep(.012)


class Playback:
    """Keep the TTS thread playing until interrupted; never touch a speaker."""
    def Speak(self, text, flags):
        assert flags == 19
        if text:
            playbacks.append(text)
        else:
            purged.append(True)

    def WaitUntilDone(self, ms):
        time.sleep(ms / 1000)
        return False


def check_decoder():
    vosk.SetLogLevel(-1)
    model = speech._load_model(vosk, HERE / "model-ru")
    for rate in (16000, 44100, 48000):
        block = rate // 16 * 2
        for phrase, want in (("Луч стоп", "стоп"), ("Луч, пауза", "пауза"),
                             ("Лучше стоп", None), ("Ключ пауза", None),
                             ("Стоп", None), ("Пауза", None), ("Луч солнца", None)):
            pcm = synth(phrase, rate) + bytes(rate * 3)
            gate = speech._Interrupt(model, rate, reply)
            seen = None
            for i in range(0, len(pcm), block):
                seen = gate.feed(pcm[i:i + block])
                if seen:
                    break
            assert seen == want, (rate, phrase, seen, want)
        print("Restricted decoder passed at", rate, "Hz")


def start_playback(v, text):
    before = len(playbacks)
    v.speak(text)
    wait(lambda: len(playbacks) == before + 1 and playbacks[-1] == text)
    return len(events)


def check_stream():
    with patch.object(sd, "query_devices", return_value={"default_samplerate": 16000}), \
            patch.object(sd, "RawInputStream", Mic), \
            patch.object(speech, "_russian_voice", Playback):
        v = speech.Voice(str(HERE / "model-ru"), lambda k, t: events.append((k, t)))
        try:
            v.start()
            wait(lambda: ("status", "Слушаю") in events)
            mic = mics[0]
            memo = synth("Открой блокнот") + bytes(48000)
            response = synth(reply)
            for command in ("Луч, стоп!", "Луч, пауза!"):
                # The assistant quotes an exact command in its own response.
                idx = start_playback(v, command)
                n = len(purged)
                mic.send(synth(command) + bytes(64000))
                time.sleep(.1)
                assert len(purged) == n and not events[idx:], events[idx:]
                v.silence()
                wait(lambda: ("done", "") in events[idx:])
            print("No self-interruption when reading quoted controls")

            idx = start_playback(v, reply)
            n = len(purged)
            mic.send(response + bytes(48000))
            mic.send(memo)
            assert len(purged) == n and not events[idx:], events[idx:]
            # Interrupt while the weaker synthetic reply continues.
            mic.send(overlap(synth("Луч пауза"), response))
            wait(lambda: ("done", "") in events[idx:])
            assert len(purged) == n + 1
            assert ("status", "Слушаю") in events[idx:]
            assert not any(k in ("final", "partial") for k, _ in events[idx:])
            assert mic.active
            print("Pause interrupted playback; no commands or partial text leaked")
            time.sleep(.45)
            mic.send(memo)
            wait(lambda: ("final", "открой блокнот") in events[idx:])
            assert sum(k == "final" for k, _ in events[idx:]) == 1
            print("Normal recognition resumed after pause")

            idx = start_playback(v, reply)
            n = len(purged)
            mic.send(overlap(synth("Луч стоп"), response))
            wait(lambda: ("done", "") in events[idx:])
            assert len(purged) == n + 1
            assert [t for k, t in events[idx:] if k == "final"] == ["стоп"], events[idx:]
            assert not any(k == "partial" for k, _ in events[idx:])
            assert not any(k == "error" for k, _ in events)
            print("Stop interrupted playback and emitted exactly one stop")
        finally:
            v.close()
        assert not mic.active


reply = "Проверь план. Для запуска нажми Выполнить."
mics, events, playbacks, purged = [], [], [], []
if __name__ == "__main__":
    check_stream()
    check_decoder()
    print("OK")
