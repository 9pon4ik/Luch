import sys, pathlib, json
from win32com.client.dynamic import Dispatch
import vosk
here=pathlib.Path(__file__).parent.resolve()
sys.path.insert(0,str(here/'src'))
import speech,planner
model=speech._load_model(vosk,here/'model-ru')
for cmd in ['Покажи зелёную кнопку','Нажми синюю кнопку','Покажи номера','Нажми номер четыре','Открой блокнот','Прокрути вниз', 'стоп']:
    v=speech._russian_voice()
    stream=Dispatch("SAPI.SpMemoryStream")
    fmt=stream.Format
    fmt.Type=18
    stream.Format=fmt
    v.AudioOutputStream=stream
    v.Speak(cmd,16)
    rec=vosk.KaldiRecognizer(model,16000)
    rec.AcceptWaveform(bytes(stream.GetData()))
    res=json.loads(rec.FinalResult()).get('text','')
    print(cmd,'=>',res,flush=True)
