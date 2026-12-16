"""Offline tests. No real input device or speaker is opened."""
import json, sys, threading, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from win32com.client.dynamic import Dispatch
import sounddevice as sd
import vosk
here=Path(__file__).parent.resolve()
sys.path.insert(0,str(here/'src'))
import speech

def memoryvoice():
    voice = original()
    stream=Dispatch("SAPI.SpMemoryStream")
    fmt=stream.Format
    fmt.Type=18   # 16 kHz, 16 bit, mono
    stream.Format=fmt
    voice.AudioOutputStream=stream
    return voice

original = speech._russian_voice
generator = memoryvoice()
print(generator.Voice.GetDescription())
generator.Speak("открой блокнот",16)
data=bytes(generator.AudioOutputStream.GetData())+bytes(64000)

def wait(predicate,seconds=10):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.01)
    if not predicate():
        raise AssertionError(str(events))

events=[]
def emit(kind,text):
    events.append((kind,text))
    print(kind,text[:50])

class Mic:
    active=False
    def __init__(self,**kw):
        assert kw['channels']==1 and kw['dtype']=='int16'
        self.feed=kw["callback"]
        self.blocks=kw["blocksize"]*2
    def __enter__(self):
        assert not any(m.active for m in mics)
        mics.append(self)
        self.active=True
        return self
    def __exit__(self,*args):
        self.active=False
    def push(self,samples,overflow=False):
        assert self.active
        for i in range(0,len(samples),self.blocks):
            try: self.feed(samples[i:i+self.blocks],0,None,SimpleNamespace(input_overflow=overflow))
            except sd.CallbackAbort: break
            time.sleep(0.015)

mics=[]
with patch.object(sd,'query_devices',return_value={'default_samplerate':16000}) as query, \
     patch.object(sd,'RawInputStream',Mic),patch.object(speech,'_russian_voice',memoryvoice):
    v=speech.Voice(str(here/'model-ru'),emit)
    assert not query.called
    v.start();v.start()
    wait(lambda: ('status','Слушаю') in events)
    assert len(mics)==1
    mics[-1].push(data)
    wait(lambda: ('final','открой блокнот') in events)
    assert any(k=='partial' for k,t in events)
    mics[-1].push(data)
    wait(lambda: events.count(('final','открой блокнот'))==2)
    v.speak('Открываю блокнот.')
    wait(lambda: ('done','') in events)
    assert ('speaking','Открываю блокнот.') in events
    assert not any(k=='error' for k,t in events)
    time.sleep(.5)
    v.stop(); v.start(); v.stop(); v.start()
    wait(lambda: len(mics)>1 and mics[-1].active)
    assert len([m for m in mics if m.active])==1
    mics[-1].push(data[:2000],overflow=True)
    wait(lambda: ('error','Звук прервался. Включите микрофон ещё раз.') in events)
    with patch.object(sd,'query_devices',side_effect=RuntimeError()):
        v.start()
        wait(lambda: any(t.startswith('Нет доступа') for k,t in events))

    class Silent:
        purge=False
        def Speak(self,text,flags):
            assert flags==19
            if not text:
                Silent.purge=True
        def WaitUntilDone(self,ms):
            time.sleep(ms/1000)
            return False
    with patch.object(speech,'_russian_voice',Silent):
        v.start()
        wait(lambda: mics[-1].active)
        v.speak('Это проверка.')
        wait(lambda: ('speaking','Это проверка.') in events)
        speech_start=len(events)
        mics[-1].push(data)
        assert not Silent.purge and ('done', '') not in events[speech_start:]
        assert not any(kind in ('partial', 'final') for kind, _ in events[speech_start:])
        v.silence()
        wait(lambda: Silent.purge)
        time.sleep(.5)
        assert events.count(('final','открой блокнот'))==2
        mics[-1].push(data)
        wait(lambda: events.count(('final','открой блокнот'))==3)
    v.stop()
    wait(lambda: not mics[-1].active)
    v.close(); count=len(events)
    v.start(); v.speak("нет")
    time.sleep(.1)
    assert len(events)==count
    assert not any(m.active for m in mics)
    bad=speech.Voice(str(here/'missing-model'),emit)
    bad.start()
    wait(lambda:any(t.startswith('Не удалось загрузить модель') for k,t in events))
    bad.close()
print('OK')
