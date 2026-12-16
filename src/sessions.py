"""Explicit local memory. No transcript, screenshots, window handles or typed text."""
import io, json, os, re, secrets, time
from pathlib import Path
from PIL import Image, ImageChops
import win32crypt, recipes

def entry_name(text):
    text=' '.join(text.split())
    if not re.fullmatch(r'[\w -]{1,40}',text,re.U):
        raise ValueError('Название из букв и цифр должно быть не длиннее 40 символов.')
    return text

def normalized(text):
    return ' '.join(text.split()).strip(' .,!?').casefold().replace('ё','е')

class Memory:
    def __init__(self, path=None):
        self.path=Path(path) if path else Path(os.environ['LOCALAPPDATA'])/'Luch'/'v2.dat'
        self.problem=''
        self.data={'pace':1,'model':'9B','voice':False,'style':'','recipes':[]}
        if self.path.is_file():
            try:
                if self.path.stat().st_size>1024*1024: raise ValueError()
                blob=win32crypt.CryptUnprotectData(self.path.read_bytes(),None,None,None,1)[1]
                self.data=self.check(json.loads(blob.decode('utf-8')))
            except Exception:
                self.problem='Не удалось открыть память Windows. Запись отключена, чтобы сохранить исходный файл.'
    @staticmethod
    def check(data):
        if not isinstance(data,dict) or data.get('model') not in ('2B','9B') or data.get('pace') not in (.5,1,2):
            raise ValueError('Проверь выбор модели и скорости.')
        if not isinstance(data.get('voice'),bool) or not isinstance(data.get('style'),str) or len(data['style'])>400:
            raise ValueError('Опиши предпочтения по ответам в пределах 400 символов.')
        rows=data.get('recipes')
        if not isinstance(rows,list) or len(rows)>40:
            raise ValueError('Можно хранить до 40 сценариев.')
        safe=[]
        for r in rows:
            name=entry_name(r['name'])
            if any(normalized(p['name'])==normalized(name) for p in safe):
                raise ValueError('Такое название уже занято.')
            if not isinstance(r.get('app'),str) or not 1<=len(r['app'])<=180 or any(ch in r['app'] for ch in '\\/\x00'):
                raise ValueError('Не удалось определить программу.')
            recipes.validate_commands(r['steps'])
            safe.append(dict(name=name,app=r['app'],steps=list(r['steps'])))
        return {'pace':data['pace'],'model':data['model'],'voice':data['voice'],
                'style':data['style'].strip(),'recipes':safe}
    def update(self,**changes):
        if self.problem: raise ValueError(self.problem)
        checked=self.check({**self.data,**changes})
        raw=json.dumps(checked,ensure_ascii=False).encode('utf-8')
        try:
            self.path.parent.mkdir(exist_ok=True,parents=True)
            data=win32crypt.CryptProtectData(raw,'Luch 2',None,None,None,1)
            tmp=self.path.with_name('.'+secrets.token_hex(10)+'.tmp')
            try:
                with tmp.open('xb') as f:
                    f.write(data); f.flush(); os.fsync(f.fileno())
                os.replace(tmp,self.path)
            finally: tmp.unlink(missing_ok=True)
        except Exception as e:
            raise ValueError('Не удалось записать память. Изменения не применены.') from e
        self.data=checked

SLOTS={'1':0,'один':0,'первое':0,'2':1,'два':1,'второе':1,'3':2,'три':2,'третье':2}
prefix=r'(?:переключись на |выбери |в )?(?:окн[ое])\s+(?:номер\s+)?(один|два|три|первое|второе|третье|1|2|3)\b'
def scoped(text):
    """Split only explicit window references. All scopes require a user-selected window."""
    if not re.match('^'+prefix,text,re.I): return None
    pieces=re.split(r'\s*(?:[,;]?\s+(?:и\s+)?(?:затем|потом|после этого)[,:\s]+|;\s*)(?='+prefix.replace('(один','(?:один')+r')',text,flags=re.I)
    out=[]
    for part in pieces:
        m=re.match('^'+prefix,part,re.I)
        if not m: raise ValueError('Укажи номер окна перед каждой частью.')
        cmd=part[m.end():].lstrip(' ,:—-').strip()
        if not cmd and len(pieces)>1: raise ValueError('Укажи команду для каждого окна.')
        out.append((SLOTS[m.group(1).lower()],cmd))
    if len(out)>8: raise ValueError('Раздели команду на части до восьми действий.')
    return out

class Changes:
    """Compare small grayscale frames. Require settling before scheduling inference."""
    def __init__(self):
        self.anchor=self.latest=None
        self.last=0; self.last_motion=0; self.pending=False
    @staticmethod
    def delta(a,b):
        if a is None or b is None: return 1
        hist=ImageChops.difference(a,b).histogram()
        return sum(hist[19:])/sum(hist)
    def feed(self,jpg,can_send=True,now=None):
        now=now if now is not None else time.monotonic()
        with Image.open(io.BytesIO(jpg)) as frame:
            thumb=frame.convert('L').resize((160,104),Image.Resampling.BILINEAR)
        diff=self.delta(thumb,self.anchor)
        motion=self.delta(thumb,self.latest)
        self.latest=thumb
        if motion>.002: self.last_motion=now
        self.pending=diff>.0018 or self.anchor is None
        due=self.anchor is None or (self.pending and now-self.last>=5.0 and
                                    (now-self.last_motion>=.55 or now-self.last>=13))
        if due and can_send:
            self.anchor=thumb; self.last=now; self.pending=False
            return True
        return False
