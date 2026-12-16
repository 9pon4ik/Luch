"""Луч — Windows desktop copilot. The only capture target is a window the user chose."""
import sys
sys.coinit_flags=2
import os, threading, time, subprocess, re
from pathlib import Path
from PySide6.QtWidgets import QMenu, QPlainTextEdit, QSizePolicy, QDialog, QMessageBox
from PySide6.QtCore import QLockFile, QStandardPaths
from visual import *
from demo import Trainer
import brain, planner, desktop, speech, recipes
from features import Features
import win32api, win32con as wc, win32gui, psutil

def async_call(fn):
    threading.Thread(target=fn,daemon=True).start()

def describe(a):
    op=a['op']
    if op in ('click','double','show'):
        return {'click':'Нажать','double':'Дважды нажать','show':'Подсветить'}[op]+' «'+a['label']+'»'
    if op=='say': return a['text']
    if op=='numbers': return 'Показать номера'
    if op=='key': return 'Клавиши '+a['key'].upper()
    if op=='scroll': return 'Прокрутить '+('вверх' if a['amount']>0 else 'вниз')+' на '+str(abs(a['amount']))
    if op=='type': return 'Ввести «'+a['text']+'»'
    if op=='launch': return 'Открыть '+('Блокнот' if a['app']=='notepad' else 'Калькулятор')
    return 'Остановить'

def get_mark(a,items):
    item=next((x for x in items if x['x']==a['x'] and x['y']==a['y'] and x['name']==a.get('label')), {})
    return {**item,**a}

def ordered(hwnd):
    rows=desktop.observe(hwnd)
    return sorted(rows,key=lambda a: (a['role'] in ('Text','Pane','Group','Window','Custom','Document'),a['y']//8,a['x']))

def fast_plan(text,items,size):
    match=re.fullmatch(r'(?:нарисуй |покажи )?(стрелк[ау]|круг|рамку) (?:к |на |вокруг |у |для )?(.+)',text.strip(),re.I)
    if match:
        shape='arrow' if match[1].lower().startswith('стрел') else ('circle' if match[1].lower()=='круг' else 'box')
        action=planner.plan('покажи '+match[2],items,size)
        if len(action)!=1 or action[0]['op']!='show': raise ValueError('Укажи один элемент.')
        action[0]['shape']=shape
        return action
    return planner.plan(text,items,size)

def appcommand(*args):
    return [sys.executable,*([] if getattr(sys,'frozen',False) else [str(Path(__file__).resolve())]),*args]

HELP="""Луч работает локально. Выбери до трёх окон или запусти тренажёр. В окне могут быть личные сведения — не выбирай его, если их не следует показывать. Снимки не записываются на диск.

БЫСТРЫЕ КОМАНДЫ
Покажи зелёную кнопку
Нарисуй стрелку на Добавить
Круг вокруг синей кнопки
Покажи номера
Нажми номер три
Прокрути вниз на два
Нажми поле заметки, затем напиши Добрый день, потом нажми Добавить
Прочитай кнопки
Нажми Ctrl+A
Открой блокнот

ЛОКАЛЬНЫЙ ИИ
Напиши вопрос о том, что видно, и нажми «Спросить ИИ». Для сложной задачи опиши цель. ИИ может предложить следующий шаг. Проверяй название окна и каждый предложенный шаг. Для голосового запроса скажи «Советник» перед вопросом.

УПРАВЛЕНИЕ
Ctrl + Alt + Пробел  —  свернуть в полоску или открыть
Ctrl + Alt + M  —  микрофон
Двойной Esc  —  остановить и отключить окно
Шапку панели можно перетаскивать мышью.
Нажимай «1×», чтобы менять паузу между шагами.
Клик по миниатюре предложит щелчок в той же точке окна.
Кнопка динамика включает озвучивание ответов. При включённом микрофоне прерви озвучку словами «Луч, пауза» или «Луч, стоп».

ВОЗМОЖНОСТИ 2.0
Для нескольких приложений нажми «+ Окно 2». Скажи «Окно два» или «Окно один нажми синюю кнопку, затем окно два нажми зелёную кнопку». Правый щелчок по вкладке меняет окно.
«Зрение» обновляет описание при изменениях в выбранном окне. Обработка локальная. Выключи режим повторным нажатием.
«Обучить» запоминает показанные кнопки навигации. Покажи цветные кнопки, нажми «Готово» на панели, дай имя. Для повтора скажи «Сценарий» и имя. Настройки и сценарии лежат в «Памяти».
Кнопка 9B / 2B меняет локальную модель. Hermes — отдельный локальный запрос. Codex отправляет только введённое задание через твой аккаунт после подтверждения.
"""

class Assistant(Features,QWidget):
    learnSignal=Signal(object,str,str)
    watchingSignal=Signal(object,bool,str)
    eventIn=Signal(object, str, object)
    speechIn=Signal(str,str)
    def __init__(self):
        super().__init__(None,Qt.Window|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setWindowTitle('Луч 2.0 • Помощник')
        self.ready=False; self.closing=False; self.target=None; self.demoProc=None; self.demoTarget=None
        self.mark=Mark(); self.brain=brain.Brain(); self.previewBusy=False
        self.voice=speech.Voice(str(ROOT/'model-ru'),self.speechIn.emit)
        self.micOn=False; self.speaking=False; self.sound=False; self.mini=False
        self.session=0; self.stopflag=threading.Event(); self.numbered=None; self.pending=None
        self.lastEsc=-100; self.prevKeys=set(); self.drag=None; self.state='idle'
        self.failures=0; self.lastbox=None; self.pace=1
        self.eventIn.connect(self.receive); self.speechIn.connect(self.speechEvent)
        outer=QVBoxLayout(self); outer.setContentsMargins(0,0,0,0)
        shell=QFrame(); shell.setObjectName('shell'); outer.addWidget(shell)
        v=QVBoxLayout(shell); v.setContentsMargins(18,15,18,14); v.setSpacing(12)
        self.symbol=label(); self.symbol.setPixmap(logo(112).scaled(34,34,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.setupFeatures()
        self.brand=label('Луч 2.0','brand')
        self.brand.setStyleSheet('font-size:19px;')
        self.brand.setMinimumWidth(76)
        self.badge=label('ЛОКАЛЬНО','green')
        self.speaker=btn('','mute','Озвучивать ответы','flat',height=31)
        self.rateBtn=btn('1×',None,'Скорость шагов • нажми, чтобы изменить','flat',height=31)
        self.rateBtn.setFixedWidth(34); self.rateBtn.clicked.connect(self.cycleRate)
        self.helpBtn=btn('','help','Команды и управление','flat',height=31)
        self.collapse=btn('','minus','Компактный режим   Ctrl+Alt+Пробел','flat',height=31)
        self.exitBtn=btn('','cross','Закрыть Луч','flat',height=31)
        self.miniMic=btn('','mic','Микрофон','mic',height=32); self.miniMic.setCheckable(True)
        self.miniStop=btn('Стоп','stop',style='danger',col='#ff9ba7',height=32)
        self.miniMic.hide(); self.miniStop.hide()
        v.addLayout(row(self.symbol,self.brand,self.badge,1,self.miniMic,self.miniStop,self.modelBtn,self.rateBtn,self.speaker,self.helpBtn,self.collapse,self.exitBtn,gap=4))
        self.body=QWidget(); v.addWidget(self.body)
        b=QVBoxLayout(self.body); b.setContentsMargins(0,0,0,0); b.setSpacing(10)
        self.pick=btn('  Выбрать окно','pick','Выбери одно приложение','target',height=42)
        self.pick.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.demo=btn('Тренажёр','play','Открыть отдельное пробное окно',height=42)
        self.detach=btn('','unsee','Отключить выбранное окно','flat',height=36); self.detach.hide()
        b.addLayout(row(self.pick,self.detach,self.demo,gap=6))
        b.addLayout(row(*self.slots,gap=6))
        self.screen=Preview(); self.screen.tapped.connect(self.point)
        b.addWidget(self.screen,6)
        self.numbers=btn('Номера','numbers','Покажи номера элементов')
        self.read=btn('Прочитать','read','Перечислить подписи')
        self.ai=btn('Спросить ИИ','stars','Локальный анализ окна на видеокарте','ai','#d6bfff')
        b.addLayout(row(self.numbers,self.read,self.watch,self.ai,gap=6))
        b.addWidget(self.watchText)
        self.box=QFrame(); self.box.setObjectName('card')
        status=QVBoxLayout(self.box); status.setContentsMargins(13,9,10,9); status.setSpacing(3)
        self.heading=label('С чего начать','green')
        self.note=QPlainTextEdit(); self.note.setReadOnly(True)
        self.note.setStyleSheet('background:transparent; color:#d5deeb; border:none; font:14px "Segoe UI";')
        self.note.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.note.setFrameShape(QFrame.NoFrame); self.note.setMinimumHeight(44)
        self.note.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
        self.note.document().setDocumentMargin(0); self.note.setTabChangesFocus(True)
        status.addLayout(row(self.heading,1,self.more,gap=2)); status.addWidget(self.note,1); b.addWidget(self.box,3)
        self.review=QWidget(); self.cancelBtn=btn('Отмена',height=37)
        self.approve=btn('Выполнить','check','Подтвердить показанные действия','primary',INK,37)
        self.review.setLayout(row(self.cancelBtn,self.approve)); self.review.hide(); b.addWidget(self.review)
        self.composer=QFrame(); self.composer.setObjectName('compose')
        c=QHBoxLayout(self.composer); c.setContentsMargins(7,7,7,7); c.setSpacing(3)
        self.mic=btn('','mic','Начать или закончить слушать   Ctrl+Alt+M','mic',height=39)
        self.mic.setCheckable(True); c.addWidget(self.mic)
        self.entry=QLineEdit(); self.entry.setAccessibleName('Команда'); self.entry.setPlaceholderText('Напиши или скажи команду…')
        self.entry.setMaxLength(2000); self.entry.setClearButtonEnabled(True); c.addWidget(self.entry,1)
        self.send=btn('','send','Выполнить команду   Enter','primary',INK,39); c.addWidget(self.send)
        b.addLayout(row(self.teach,self.recall,self.hermes,self.codex,gap=6))
        b.addWidget(self.composer)
        self.live=label('Микрофон выключен','small')
        self.esc=label('Esc × 2','small'); self.stopBtn=btn('Стоп','stop','Остановить всё   Esc × 2','danger','#ff9ba7',32)
        b.addLayout(row(self.live,1,self.esc,self.stopBtn))
        self.speaker.clicked.connect(self.toggleSound); self.exitBtn.clicked.connect(self.close)
        self.helpBtn.clicked.connect(self.help); self.collapse.clicked.connect(self.fold)
        self.mic.clicked.connect(self.toggleMic); self.miniMic.clicked.connect(self.toggleMic)
        self.pick.clicked.connect(self.selectMenu); self.demo.clicked.connect(self.training)
        self.detach.clicked.connect(lambda:self.choose(None))
        self.stopBtn.clicked.connect(self.halt); self.miniStop.clicked.connect(self.halt)
        self.approve.clicked.connect(self.accept); self.cancelBtn.clicked.connect(self.decline)
        self.send.clicked.connect(self.typed); self.entry.returnPressed.connect(self.typed)
        self.ai.clicked.connect(lambda:self.typed(True))
        self.numbers.clicked.connect(lambda:self.submit('Покажи номера'))
        self.read.clicked.connect(lambda:self.submit('Что на экране'))
        self.previewTimer=QTimer(self); self.previewTimer.timeout.connect(self.updatePreview)
        self.previewTimer.start(360)
        self.keyboardTimer=QTimer(self); self.keyboardTimer.timeout.connect(self.keys)
        self.keyboardTimer.start(28)
        self.idleTimer=QTimer(self); self.idleTimer.timeout.connect(self.brain.idle); self.idleTimer.start(20000)
        self.normalH=min(762,QApplication.primaryScreen().availableGeometry().height()-26)
        self.setFixedSize(482,max(650,self.normalH))
        bounds=QApplication.primaryScreen().availableGeometry()
        self.move(bounds.right()-self.width()-30,max(2,bounds.center().y()-self.height()//2))
        self.ready=True; self.choose(None); self.applyPrefs()
    def setStatus(self,title,text,voice=False):
        self.heading.setText(title)
        self.note.setPlainText(str(text)); self.note.verticalScrollBar().setValue(0)
        if voice and self.sound: self.voice.speak(str(text)[:550])
    def help(self):
        d=QDialog(self); d.setWindowTitle('Как работает Луч'); d.resize(475,520)
        d.setStyleSheet('QDialog,QPlainTextEdit{background:#161d26;color:#e3eaf4;border:0;}')
        lay=QVBoxLayout(d); lay.setContentsMargins(20,18,20,18)
        t=QPlainTextEdit(HELP); t.setReadOnly(True); lay.addWidget(t)
        ok=btn('Понятно',style='primary'); ok.clicked.connect(d.close); lay.addWidget(ok); d.exec()
    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton and e.pos().y()<54:
            self.windowHandle().startSystemMove()
    def fold(self):
        self.mini=not self.mini
        self.body.setVisible(not self.mini); self.helpBtn.setVisible(not self.mini)
        self.miniMic.setVisible(self.mini); self.miniStop.setVisible(self.mini)
        self.badge.setVisible(not self.mini); self.speaker.setVisible(not self.mini)
        self.rateBtn.setVisible(not self.mini); self.modelBtn.setVisible(not self.mini)
        self.modeLabel()
        self.collapse.setIcon(icon('expand' if self.mini else 'minus'))
        self.collapse.setToolTip('Развернуть' if self.mini else 'Компактный режим')
        self.setFixedSize(482,66 if self.mini else max(650,self.normalH))
        if not self.mini:
            screen=self.screenAtPoint()
            self.move(max(screen.left(),min(self.x(),screen.right()-self.width())),max(screen.top(),min(self.y(),screen.bottom()-self.height())))
            self.entry.setFocus()
    def screenAtPoint(self):
        return (QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()).availableGeometry()
    def keys(self):
        keys={k for k in (27,17,18,32,77) if win32api.GetAsyncKeyState(k)&0x8000}
        new=keys-self.prevKeys; self.prevKeys=keys
        if 27 in new:
            now=time.monotonic()
            if now-self.lastEsc<.7: self.halt(); self.lastEsc=-100
            else: self.lastEsc=now
        if {17,18}.issubset(keys):
            if 32 in new: self.fold()
            if 77 in new: self.toggleMic()
    def toggleSound(self):
        self.sound=not self.sound
        self.speaker.setIcon(icon('sound' if self.sound else 'mute',MINT if self.sound else DIM))
        self.speaker.setToolTip('Выключить озвучивание' if self.sound else 'Озвучивать ответы')
        if not self.sound: self.voice.silence()
    def cycleRate(self):
        self.pace={1:2,2:.5,.5:1}[self.pace]
        self.rateBtn.setText({1:'1×',2:'2×',.5:'0,5×'}[self.pace])
    def toggleMic(self):
        if self.recording or self.modal:
            self.mic.setChecked(self.micOn); self.miniMic.setChecked(self.micOn); return
        self.micOn=not self.micOn
        self.mic.setChecked(self.micOn); self.miniMic.setChecked(self.micOn)
        if self.micOn: self.voice.start()
        else: self.voice.stop()
    def speechEvent(self,k,t):
        if self.closing: return
        if k=='partial' and t.strip().lower() in ('стоп','луч стоп') and self.micOn:
            self.halt(); return
        if k=='stopped':
            self.micOn=False; self.mic.setChecked(False); self.miniMic.setChecked(False)
            self.live.setText('Микрофон выключен')
        elif k=='error':
            self.setStatus('Голос',t)
        elif k=='status' and self.micOn: self.live.setText(t)
        elif k=='partial' and self.micOn:
            self.live.setText(self.live.fontMetrics().elidedText(t or 'Слушаю',Qt.ElideRight,218))
        elif k=='final' and self.micOn and t:
            self.live.setText('Слушаю')
            self.submit(t)
        elif k=='speaking': self.live.setText('Говорю   ·   «Луч, пауза»' if self.micOn else 'Озвучиваю ответ…')
        elif k=='done': self.live.setText('Слушаю' if self.micOn else 'Микрофон выключен')
        self.modeLabel()
    def modeLabel(self):
        state='Обучение' if self.recording else ('Зрение' if self.watching else ('Слушаю' if self.micOn else ''))
        self.badge.setText('● МИКР.' if self.micOn else 'ЛОКАЛЬНО')
        if self.state=='agent' and self.responder=='codex': self.badge.setText('OPENAI')
        self.brand.setText('Луч  •  '+state if self.mini and state else 'Луч 2.0')
    def cancel(self):
        self.stopflag.set(); self.stopflag=threading.Event(); self.pending=None
        self.review.hide(); self.mark.hide(); self.state='idle'; self.numbered=None
        self.responder=None; self.modeLabel()
        self.voice.silence()
    def halt(self):
        if self.modal is not None: self.modal.reject()
        self.stopTeaching(); self.stopWatch(); self.windows3=[None,None,None]; self.selected=0
        self.voice.stop(); self.micOn=False
        self.brain.stop(); self.choose(None); self.entry.clear()
        if self.mini: self.fold()
        self.setStatus('Остановлено','Микрофон и просмотр выключены. Выбери окно, чтобы начать заново.')
    def decline(self):
        self.cancel(); self.setStatus('Отменено','Можно дать другую команду.')
    def closeEvent(self,event):
        self.closing=True; self.stopTeaching(); self.stopWatch(); self.cancel(); self.voice.close(); self.brain.stop()
        self.previewTimer.stop(); self.mark.close(); event.accept()
        QApplication.quit()
    def choose(self,w,index=None):
        self.stopTeaching(); self.stopWatch()
        if index is not None: self.selected=index
        if w:
            existing=next((i for i,win in enumerate(self.windows3) if win and win['hwnd']==w['hwnd'] and win['pid']==w['pid']),None)
            if existing is not None: self.selected=existing
        self.windows3[self.selected]=w
        self.cancel(); self.session+=1; self.target=w; self.lastbox=None; self.failures=0
        self.screen.clear()
        self.numbers.setEnabled(bool(w)); self.read.setEnabled(bool(w)); self.ai.setEnabled(bool(w) and brain.available())
        self.detach.setVisible(bool(w)); self.renderSlots()
        if w is None:
            self.pick.setText('  Выбрать окно'); self.pick.setToolTip('Выбери открытое окно')
            self.setStatus('Быстрый старт','Открой тренажёр или выбери окно. Попробуй «Покажи номера». Для наблюдения включи «Зрение».')
        else:
            self.setTargetText(w['title'])
            self.screen.clear('Подключаю окно…','Только на этом компьютере')
            if w==self.demoTarget:
                self.setStatus('Тренажёр подключён','Попробуй «Нажми синюю кнопку» или «Покажи номера». Затем можно ввести заметку.')
            else:
                self.setStatus('Окно подключено','Скажи «Покажи номера» или нажми на точку в миниатюре. Перед вводом я покажу план.')
            self.updatePreview()
    def setTargetText(self,title):
        self.pick.setText('  '+self.pick.fontMetrics().elidedText(title,Qt.ElideMiddle,175).replace('&','&&'))
        self.pick.setToolTip(title)
    def training(self):
        if self.demoTarget:
            try:
                current=desktop._validate(self.demoTarget['hwnd'],self.demoTarget['pid'])
                self.choose(current)
                try: win32gui.SetForegroundWindow(current['hwnd'])
                except Exception: pass
                return
            except Exception: pass
        self.choose(None)
        self.setStatus('Тренажёр','Открываю пробное окно…')
        try: self.demoProc=subprocess.Popen(appcommand('--demo'),cwd=str(ROOT),creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception:
            self.setStatus('Запуск','Не удалось открыть тренажёр.'); return
        token=self.session
        def wait(n):
            if self.session!=token or self.closing: return
            try:
                pid=self.demoProc.pid
                pids={pid}|{p.pid for p in psutil.Process(pid).children(recursive=True)}
                for w in desktop.windows():
                    if w['pid'] in pids and 'Тренажёр' in w['title']:
                        self.demoTarget=w; self.choose(w); return
            except psutil.Error: pass
            if n>0: QTimer.singleShot(170,lambda:wait(n-1))
            else: self.setStatus('Тренажёр','Выбери «Луч • Тренажёр» в списке окон.')
        QTimer.singleShot(350,lambda:wait(45))
    def updatePreview(self):
        if self.closing or self.previewBusy or not self.target: return
        w=self.target; token=self.session
        try:
            d=desktop._validate(w['hwnd'],w['pid']); box=desktop.rect(w['hwnd'])
            if self.lastbox and box!=self.lastbox:
                self.mark.hide(); self.numbered=None
            self.lastbox=box
            if w['title']!=d['title']:
                self.setTargetText(d['title']); self.target=d; self.windows3[self.selected]=d; self.renderSlots()
                if self.pending: self.decline()
                if self.recording:
                    self.stopTeaching()
                    self.setStatus('Запись завершена','Заголовок изменился. Выбери окно и начни обучение заново.')
        except Exception:
            self.choose(None); self.setStatus('Окно отключено','Окно закрыто, свёрнуто или недоступно. Выбери его снова.'); return
        if self.mini and self.watching is None: return
        self.previewBusy=True
        def worker():
            try: result=capture(w['hwnd'],w['pid'])
            except Exception as e: result=None
            self.eventIn.emit(token,'frame',result)
        async_call(worker)
    def receive(self,token,kind,msg):
        if self.closing: return
        if kind=='frame':
            self.previewBusy=False
            if token!=self.session or not self.target: return
            if msg:
                self.screen.setshot(msg); self.failures=0; self.feedVision(msg)
            else:
                self.failures+=1
                if self.failures>=3: self.screen.clear('Нет изображения','Попробуй команду «Покажи номера»')
            return
        if token is not self.stopflag or token.is_set(): return
        if kind=='error':
            self.state='idle'; self.mark.hide(); self.modeLabel()
            if self.mini: self.fold()
            self.setStatus('Не получилось',msg,True)
        elif kind=='plan': self.present(msg)
        elif kind=='agent':
            self.state='idle'; self.modeLabel(); self.setStatus(msg[0]+'   ·   ответ',msg[1])
            if self.mini: self.fold()
        elif kind=='lesson': self.editLesson(msg)
        elif kind=='message': self.setStatus(*msg)
        elif kind=='mark': self.mark.display(*msg)
        elif kind=='done':
            self.state='idle'; self.setStatus('Готово',msg,True)
            if self.mini and not self.sound: self.fold()
        elif kind=='next':
            q,hist=msg
            self.submit(q,True,hist)
    def typed(self,ai=False):
        text=self.entry.text().strip()
        if not text and ai: text='Опиши, что видно в этом окне.'
        if not text: self.entry.setFocus(); return
        self.entry.clear(); self.submit(text,ai)
    def point(self,x,y):
        if not self.target or not self.screen.box or self.recording: return
        self.cancel()
        a={'op':'click','label':f'Точка {x} × {y}','x':x,'y':y,'manual':True}
        self.present(([a],[],self.screen.box,self.target,'',[],False))
    def submit(self,text,ai=False,history=None):
        text=text.strip(); hist=history or []
        if not text: return
        if text.lower().strip(' !.,') in ('стоп','луч стоп','хватит','остановись','отмена','стоп всё','отключись','stop'):
            self.halt(); return
        if self.recording or self.modal: return
        numbered=self.numbered if self.mark.isVisible() else None
        self.cancel()
        flag=self.stopflag
        if not hist and self.route(text,fast_plan,ordered): return
        if text.lower().startswith('советник '): ai=True; text=text[9:].strip()
        if brain.available() and re.match(r'^(что за |как |како|каки|кака|почему |зачем |расскажи |опиши,? |помоги |подскажи |объясни )',text.lower()):
            ai=True
        if text.lower() in ('открой тренажер','открой тренажёр','тренажёр','тренажер'):
            self.training(); return
        target=self.target
        self.state='planning'
        self.setStatus('Локальный ИИ  ·  анализирую окно…' if ai else 'Проверяю команду…',text)
        def work():
            try:
                if not target:
                    if ai: raise ValueError('Сначала выбери окно.')
                    try: ops=planner.plan(text,[],(0,0))
                    except ValueError: raise ValueError('Сначала выбери окно или открой тренажёр.')
                    if ops[0]['op'] not in ('launch','stop'): raise ValueError('Сначала выбери окно.')
                    self.eventIn.emit(flag,'plan',(ops,[],None,None,text,[],False)); return
                h=target['hwnd']; pid=target['pid']; desktop._validate(h,pid)
                box=desktop.rect(h); size=box[2:]
                try: items=ordered(h)
                except desktop.SafetyError:
                    if not ai: raise
                    items=[]
                if flag.is_set(): return
                if ai:
                    try:
                        jpg,foundbox=capture(h,pid)
                        if foundbox!=box: raise ValueError()
                    except Exception: jpg=None
                    if not jpg and not items: raise ValueError('Не вижу содержимое окна.')
                    ops=[self.brain.ask(text,items,size,jpg,hist,flag)]
                    if hist and describe(ops[0])==hist[-1] and ops[0]['op']!='say':
                        raise ValueError('ИИ повторил шаг. Чтобы избежать повторного действия, дал паузу.')
                else:
                    if numbered is not None and 'номер' in text.lower() and 'номера' not in text.lower() and items!=numbered:
                        raise ValueError('Интерфейс изменился. Обнови номера.')
                    ops=fast_plan(text,items,size)
                if desktop.rect(h)!=box or desktop._validate(h,pid)['title']!=target['title']:
                    raise ValueError('Окно изменилось. Повтори команду.')
                self.eventIn.emit(flag,'plan',(ops,items,box,target,text,hist,ai))
            except Exception as e: self.eventIn.emit(flag,'error',friendly(e))
        async_call(work)

    def present(self,plan):
        ops,items,box,target,query,hist,ai=plan
        op=ops[0]['op']
        if op=='stop': self.halt(); return
        if len(ops)==1 and op=='say':
            self.state='idle'
            if self.mini and not self.sound: self.fold()
            self.setStatus('Ответ локальной модели' if ai else 'В окне',ops[0]['text'],True); return
        if len(ops)==1 and op in ('numbers','show'):
            if op=='numbers' and not items:
                self.setStatus('Нет подписей','Используй миниатюру или задай вопрос по изображению через «Спросить ИИ».'); self.state='idle'; return
            self.state='idle'
            try:
                if win32gui.GetForegroundWindow()!=target['hwnd']: win32gui.SetForegroundWindow(target['hwnd'])
            except Exception: pass
            if op=='numbers':
                self.numbered=items
                self.mark.display(box,items,True,14000)
                self.setStatus('Нумерация на 14 секунд','Скажи «Нажми номер три». Показываю до 80 меток, если хватает места.',True)
            else:
                self.mark.display(box,[get_mark(ops[0],items)])
                self.setStatus('Подсветка',ops[0]['label'],True)
            return
        # Auto-run only explicit fast commands in the trainer process launched by this instance.
        if (target and target==self.demoTarget and self.demoProc and self.demoProc.poll() is None
            and not ai and not any(a.get('recipe') or a.get('manual') or a['op']=='launch' for a in ops)):
            self.perform(plan); return
        if self.mini: self.fold()
        self.pending=plan; self.state='review'
        if box and op in ('click','double'): self.mark.display(box,[get_mark(ops[0],items)],False,6500)
        self.review.show()
        self.setStatus(('Предложение ИИ' if ai else 'Подтверди действие')+('  ·  Шагов — '+str(len(ops)) if len(ops)>1 else ''),
            '\n'.join(f'{i+1}. '+(f'Окно {a["scope"][0]+1}  ·  {a["scope"][1]["title"][:30]}   →   ' if 'scope' in a else '')+describe(a) for i,a in enumerate(ops)))
        if ai: self.approve.setText('Выполнить шаг')
        else: self.approve.setText('Выполнить')
        if self.sound: self.voice.speak('Проверь план. Для запуска нажми Выполнить.')
        QTimer.singleShot(45000,lambda p=plan:self.decline() if self.pending is p else None)
    def accept(self):
        if not self.pending: return
        plan=self.pending; self.pending=None
        self.review.hide(); self.mark.hide(); self.voice.silence()
        self.perform(plan)
    def perform(self,plan):
        ops,items,box,target,query,hist,ai=plan
        flag=self.stopflag
        self.state='running'
        self.setStatus('Выполняю…',describe(ops[0]))
        def worker():
            try:
                summaries=[]; pos=None
                if flag.wait(.18): return
                for i,a in enumerate(ops):
                    if flag.is_set(): return
                    op=a['op']
                    if op=='launch':
                        app={'notepad':'notepad.exe','calc':'calc.exe'}[a['app']]
                        subprocess.Popen([str(Path(os.environ['SystemRoot'])/'System32'/app)])
                        self.eventIn.emit(flag,'done','Приложение запущено. Выбери его в списке окон.'); return
                    dest=target; bounds=box
                    if 'scope' in a:
                        _,dest,bounds=a['scope']
                    h=dest['hwnd']; pid=dest['pid']
                    if (desktop._validate(h,pid)['title']!=dest['title'] or desktop.rect(h)!=bounds):
                        raise ValueError('Окно изменилось. Повтори команду.')
                    if pos is not None and (win32gui.GetCursorPos()!=pos or win32gui.GetForegroundWindow()!=last_handle):
                        raise ValueError('Управление перешло к тебе. Остальные шаги остановлены.')
                    if op in ('click','double') and not a.get('manual'):
                        now=ordered(h)
                        if a.get('recipe'): recipes.validate_replay(['Нажми '+a['label']],now,bounds[2:])
                        if not any(r['name']==a['label'] and (r['x'],r['y'])==(a['x'],a['y']) for r in now):
                            raise ValueError('Элемент переместился или исчез. Повтори поиск.')
                    if op=='show':
                        self.eventIn.emit(flag,'mark',(box,[get_mark(a,items)],False,3500))
                        summaries.append(a['label'])
                    elif op=='numbers':
                        self.eventIn.emit(flag,'mark',(box,items,True,7500)); summaries.append('Номера показаны.')
                    elif op=='say': summaries.append(a['text'])
                    else:
                        summaries.append(desktop.execute(h,pid,a,flag.is_set)); pos=win32gui.GetCursorPos(); last_handle=h
                    if i+1<len(ops):
                        self.eventIn.emit(flag,'message',(f'Шаг {i+2} из {len(ops)}',describe(ops[i+1])))
                        if flag.wait(.48/self.pace): return
                if ai and len(hist)<4 and not flag.wait(.6):
                    self.eventIn.emit(flag,'next',(query,hist+[describe(ops[0])]))
                else:
                    summary=' '.join(summaries)
                    if len(ops)>1 and all(a['op'] in ('key','click','type','scroll','double') for a in ops):
                        summary=f'Выполнено шагов — {len(ops)}. Последнее действие — '+describe(ops[-1]).lower()+'.'
                    elif len(ops)==1 and ops[0]['op']=='click':
                        summary='Нажато «'+ops[0]['label']+'».'
                    self.eventIn.emit(flag,'done',summary)
            except Exception as e:
                self.eventIn.emit(flag,'error',friendly(e))
        async_call(worker)

def friendly(e):
    if isinstance(e,(desktop.SafetyError,ValueError)): return str(e)[:320]
    return 'Не удалось выполнить действие. Проверь доступность окна. ('+type(e).__name__+')'

def run():
    app=QApplication(sys.argv)
    app.setApplicationName('Луч')
    app.setStyle('Fusion'); app.setStyleSheet(STYLES)
    app.setWindowIcon(QIcon(logo(192)))
    if '--demo' in sys.argv:
        window=Trainer()
    else:
        lock=QLockFile(str(Path(QStandardPaths.writableLocation(QStandardPaths.TempLocation))/'Luch-Assistant-v1.lock'))
        if not lock.tryLock(0):
            h=win32gui.FindWindow(None,'Луч 2.0 • Помощник')
            if h:
                try: win32gui.SetForegroundWindow(h)
                except Exception: pass
            else: QMessageBox.information(None,'Луч','Программа уже запущена.')
            return 0
        window=Assistant()
    window.show()
    if isinstance(window,Assistant): window.entry.setFocus()
    return app.exec()

if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(run())
