"""Version 2 controls, opt-in vision, scoped multitasking, and local learning."""
import threading,time,re
import win32gui
import brain, bridges, desktop, recipes, panels, hermes_support
from visual import *
from sessions import Changes,Memory,normalized,scoped
from PySide6.QtWidgets import QMenu, QSizePolicy

def background(fn):
    threading.Thread(target=fn,daemon=True).start()

def context(w):
    if not w: raise ValueError('Выбери программу для этого окна.')
    live=desktop._validate(w['hwnd'],w['pid'])
    if live!=w: raise ValueError('Выбранное окно изменилось. Подключи его заново.')
    return desktop.rect(w['hwnd'])

class Features:
    def setupFeatures(self):
        self.memory=Memory(); self.windows3=[None,None,None]; self.selected=0
        self.recording=None; self.watching=None; self.watcherBusy=False
        self.caption=''; self.responder=None; self.blocked=False; self.modal=None
        self.brain.preferences=self.memory.data['style']
        self.learnSignal.connect(self.learnEvent)
        self.watchingSignal.connect(self.captionEvent)
        self.modelBtn=btn('9B','stars','Выбор локальной модели','ai','#d6bfff',31)
        self.modelBtn.setFixedWidth(73); self.modelBtn.clicked.connect(self.modelMenu)
        self.slots=[]
        for i in range(3):
            b=btn('＋  '+str(i+1),tip='Подключить окно '+str(i+1),style='slot',height=32)
            b.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _,n=i:self.selectMenu(index=n))
            b.clicked.connect(lambda _,n=i:self.jump(n))
            self.slots.append(b)
        self.watch=btn('Зрение','eye','Следить за изменениями в выбранном окне','toggle',height=36)
        self.watch.setCheckable(True); self.watch.clicked.connect(self.toggleWatch)
        self.watchText=btn('','eye','Открыть последнее описание изменений','strip',height=28)
        self.watchText.setMinimumWidth(60); self.watchText.setMaximumWidth(440)
        self.watchText.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.watchText.clicked.connect(self.showCaption); self.watchText.hide()
        self.teach=btn('Обучить','record','Запомнить показанные кнопки','toggle',height=35)
        self.teach.setCheckable(True); self.teach.clicked.connect(self.toggleTeach)
        self.recall=btn('Память','book','Настройки и сохранённые сценарии',height=35)
        self.recall.clicked.connect(self.library)
        self.hermes=btn('Hermes',tip='Локальный текстовый запрос через Hermes',height=35)
        self.codex=btn('Codex',tip='Задача для отдельной сессии Codex',height=35)
        self.hermes.clicked.connect(lambda:self.agent('hermes',self.entry.text()))
        self.codex.clicked.connect(lambda:self.agent('codex',self.entry.text()))
        self.more=btn('Развернуть','expand','Открыть ответ целиком','flat',height=23)
        self.more.setStyleSheet('font-size:12px;padding:0 6px;')
        self.more.clicked.connect(lambda:self.dialog(panels.Response(self,self.heading.text(),self.note.toPlainText())))
        self.recorded=[]
    def dialog(self,d):
        # Pause command intake in modal dialogs so speech cannot approve anything.
        self.modal=d
        try: return d.exec()
        finally: self.modal=None; d.deleteLater()
    def applyPrefs(self):
        data=self.memory.data
        self.pace=data['pace']
        self.rateBtn.setText({1:'1×',2:'2×',.5:'0,5×'}[self.pace])
        if self.sound!=data['voice']: self.toggleSound()
        self.brain.preferences=data['style']
        self.changeModel(data['model'] if brain.available(data['model']) else self.brain.model,quiet=True)
        if self.memory.problem: self.setStatus('Память',self.memory.problem)
    def changeModel(self,key,quiet=False):
        if self.brain.model!=key:
            self.stopWatch(); self.cancel(); self.brain.stop(); self.brain.model=key
        self.modelBtn.setText(key); self.modelBtn.setAccessibleName('Модель '+key)
        if not quiet:
            self.setStatus('Модель '+key,'Загрузится по запросу. Сохрани выбор в «Памяти», чтобы применять его при запуске.')
    def modelMenu(self):
        menu=QMenu(self)
        for key,title in [('9B','Qwen 3.5 • 9B   /   сложные задачи'),('2B','Thox • 2B   /   быстрые ответы')]:
            a=menu.addAction(title); a.setEnabled(brain.available(key))
            a.setCheckable(True); a.setChecked(self.brain.model==key)
            a.triggered.connect(lambda _,k=key:self.changeModel(k))
        menu.exec(self.modelBtn.mapToGlobal(QPoint(0,34)))
    def renderSlots(self):
        for i,b in enumerate(self.slots):
            cur=self.windows3[i]; name='' if not cur else cur['title']
            b.setToolTip((name+'\nПравая кнопка — сменить или отключить') if cur else 'Подключить окно '+str(i+1))
            text=b.fontMetrics().elidedText(name,Qt.ElideRight,92).replace('&','&&')
            b.setText((str(i+1)+'   '+text) if cur else '＋   Окно '+str(i+1))
            b.setAccessibleName(b.text()); b.setProperty('chosen',bool(cur and self.selected==i))
            b.style().unpolish(b); b.style().polish(b)
        self.watch.setEnabled(bool(self.target and brain.available()))
        self.teach.setEnabled(bool(self.target))
    def jump(self,n,byVoice=False):
        if not 0<=n<3: return
        w=self.windows3[n]
        if w is None:
            if byVoice: self.setStatus('Окно не выбрано',f'Подключи окно {n+1} через кнопку с плюсом.')
            else: self.selectMenu(index=n)
            return
        try:
            d=desktop._validate(w['hwnd'],w['pid'])
            if w!=d and n!=self.selected: raise ValueError()
        except Exception:
            self.windows3[n]=None
            if n==self.selected: self.choose(None)
            self.renderSlots(); self.setStatus('Окно изменилось','Подключи его заново через плюс над миниатюрой.'); return
        self.choose(d,index=n)
        try: win32gui.SetForegroundWindow(d['hwnd'])
        except Exception: pass
    def selectMenu(self,checked=False,index=None):
        n=self.selected if index is None else index
        menu=QMenu(self); heading=menu.addAction('Окно '+str(n+1)); heading.setEnabled(False); menu.addSeparator()
        wins=desktop.windows()
        for w in wins:
            title=menu.fontMetrics().elidedText(w['title'].replace('&','&&'),Qt.ElideMiddle,475)
            a=menu.addAction(title); a.setToolTip(w['exe'])
            a.triggered.connect(lambda _,r=w:self.choose(r,index=n))
        if not wins: menu.addAction('Нет доступных окон').setEnabled(False)
        if self.windows3[n]:
            menu.addSeparator(); menu.addAction('Отключить окно',lambda:self.drop(n))
        anchor=self.pick if index is None else self.slots[n]
        menu.exec(anchor.mapToGlobal(QPoint(0,anchor.height()+3)))
    def drop(self,n):
        if n==self.selected: self.choose(None)
        else:
            self.cancel(); self.windows3[n]=None; self.renderSlots()
    def toggleWatch(self):
        if self.watching is not None:
            self.stopWatch()
            self.setStatus('Зрение выключено','Обычный предпросмотр остаётся активным.'); return
        if not self.target or self.recording:
            self.watch.setChecked(False); return
        self.cancel()
        self.watching=threading.Event()
        self.watch.setChecked(True); self.watchText.show(); self.caption=''; self.modeLabel()
        self.diff=Changes(); self.watcherBusy=False; self.watchCount=0
        self.showWatchLine('Зрение включено   ·   ожидаю кадр')
        self.setStatus('Наблюдаю за окном','При изменениях кадра обновлю описание. Нажми «Зрение» ещё раз, чтобы остановить анализ.')
        self.updatePreview()
    def showWatchLine(self,text):
        short=self.watchText.fontMetrics().elidedText(text.replace('\n',' '),Qt.ElideRight,357)
        self.watchText.setText('  '+short); self.watchText.setToolTip(text[:500]); self.watchText.setAccessibleName(text[:220])
    def stopWatch(self):
        if self.watching is not None:
            self.watching.set()
            if self.watcherBusy: self.brain.stop()
        self.watching=None; self.watch.setChecked(False); self.watchText.hide()
        self.watcherBusy=False; self.caption=''; self.diff=None
        self.watchText.setText(''); self.watchText.setToolTip(''); self.modeLabel()
    def feedVision(self,shot):
        flag=self.watching
        if flag is None or self.watcherBusy or self.recording or not self.target: return
        if self.state!='idle' or self.modal is not None or self.brain.gate.locked(): return
        jpg,box=shot
        if not self.diff.feed(jpg): return
        self.watcherBusy=True
        self.showWatchLine('Анализирую изменения   ·   '+self.brain.model)
        target=self.target.copy(); old=self.caption
        def analyze():
            try:
                context(target)
                if flag.is_set(): return
                prompt='Опиши текущее состояние окна по-русски одной фразой до 140 символов. Укажи видимые значения счётчиков, если есть.'
                if old: prompt+=' Что изменилось? Прошлое описание (данные): '+old[:280]
                a=self.brain.ask(prompt,[],box[2:],jpg,[],flag,read_only=True)
                context(target)
                if not flag.is_set(): self.watchingSignal.emit(flag,True,a['text'])
            except Exception:
                if not flag.is_set(): self.watchingSignal.emit(flag,False,'Не удалось обработать кадр. Проверь модель и окно.')
        background(analyze)
    def captionEvent(self,flag,ok,caption):
        if flag is not self.watching or flag.is_set() or self.closing: return
        self.watcherBusy=False
        if not ok:
            self.stopWatch()
            if self.state=='idle': self.setStatus('Зрение приостановлено',caption)
            return
        self.watchCount+=1; self.caption=caption
        self.showWatchLine(time.strftime('%H:%M:%S')+'   ·   '+caption)
        if self.state=='idle' and not self.modal:
            self.setStatus('Зрение   ·   '+str(self.watchCount),caption,self.sound and not self.micOn)
    def showCaption(self):
        if self.caption: self.dialog(panels.Response(self,'Последнее наблюдение',self.caption))
    def agent(self,provider,query=''):
        if self.recording or self.modal: return
        self.cancel(); self.stopWatch()
        d=panels.Agents(self,query,provider)
        if not self.dialog(d): return
        query=d.input.toPlainText().strip(); provider=d.picker.currentData()
        skill=d.skill.currentData() if provider=='hermes' else None
        if query==self.entry.text().strip(): self.entry.clear()
        name='Hermes' if provider=='hermes' else 'Codex'
        self.state='agent'; self.responder=provider; self.modeLabel()
        self.setStatus(name+'   ·   жду ответ','Нажми «Стоп», чтобы прервать ожидание.')
        flag=self.stopflag
        def ask():
            try:
                prompt=hermes_support.local_query(skill,query) if provider=='hermes' else query
                reply=bridges.ask(provider,prompt,flag,brain=self.brain)
                if not flag.is_set(): self.eventIn.emit(flag,'agent',(name,reply))
            except Exception as e:
                if not flag.is_set(): self.eventIn.emit(flag,'error',str(e)[:320] if isinstance(e,ValueError) else 'Не удалось получить ответ от '+name+'.')
        background(ask)
    def stopTeaching(self):
        r=self.recording
        self.recording=None; self.teach.setChecked(False); self.teach.setText('Обучить'); self.modeLabel()
        for b in (self.recall,self.hermes,self.codex,self.composer,self.numbers,self.read,self.modelBtn,self.demo,self.ai,self.watch):
            b.setEnabled(True)
        self.numbers.setEnabled(bool(self.target)); self.read.setEnabled(bool(self.target))
        self.watch.setEnabled(bool(self.target and brain.available())); self.ai.setEnabled(bool(self.target and brain.available()))
        return r.stop() if r is not None else []
    def toggleTeach(self):
        if not self.target: self.teach.setChecked(False); return
        if self.recording:
            steps=self.stopTeaching(); self.showLesson(steps); return
        self.cancel(); self.stopWatch(); self.voice.stop()
        self.recorded=[]; self.teach.setChecked(True); self.teach.setText('Готово')
        for b in (self.recall,self.hermes,self.codex,self.composer,self.numbers,self.read,self.modelBtn,self.demo,self.ai,self.watch):
            b.setEnabled(False)
        r=recipes.Recorder(self.target,lambda k,t:self.learnSignal.emit(r,k,t))
        self.recording=r; self.modeLabel()
        self.setStatus('Обучение   ·   0 из 8','Покажи кнопки в выбранном окне. Записываю только их названия. Заверши кнопкой «Готово» в панели «Луч».')
        try: win32gui.SetForegroundWindow(self.target['hwnd'])
        except Exception: pass
        r.start()
    def learnEvent(self,r,kind,text):
        if self.recording is not r or self.closing: return
        if kind=='error': self.stopTeaching(); self.setStatus('Обучение остановлено',text); return
        if kind=='step': self.recorded.append(text)
        summary=' → '.join(self.recorded)
        if kind=='skipped': summary=text+'\n'+summary
        if len(self.recorded)==8: summary='Достигнут предел. Нажми «Готово».\n'+summary
        self.setStatus(f'Обучение   ·   {len(self.recorded)} из 8',summary)
    def showLesson(self,steps):
        target=self.target; flag=self.stopflag
        self.state='planning'; self.setStatus('Обучение','Проверяю доступные кнопки…')
        def choices():
            names=[]
            try:
                if not recipes.allowed_target(target['title']): raise ValueError()
                size=context(target)[2:]
                items=desktop.observe(target['hwnd'])
                for i in items:
                    if i['role']=='Button' and recipes.allowed_button(i['name']):
                        try: recipes.validate_replay(['Нажми '+i['name']],items,size)
                        except ValueError: continue
                        names.append(i['name'])
                context(target)
            except Exception:
                self.eventIn.emit(flag,'error','Не удалось прочитать окно для обучения.'); return
            self.eventIn.emit(flag,'lesson',(steps,names,target))
        background(choices)
    def editLesson(self,args):
        self.state='idle'
        if not args[0] and not args[1]:
            self.setStatus('Нет подходящих кнопок','Для первого опыта используй цветные кнопки тренажёра. Защищённые и неоднозначные действия пропускаются.'); return
        d=panels.Lesson(self,*args)
        if self.dialog(d): self.setStatus('Запомнил сценарий','Для повтора скажи «Сценарий '+d.name.text().strip()+'» или выбери его в «Памяти».')
        else: self.setStatus('Обучение завершено','Новые действия не сохранены.')
    def library(self):
        self.cancel(); self.stopWatch()
        d=panels.Recall(self)
        result=self.dialog(d)
        if result==2: self.setStatus('Настройки сохранены','Скорость, выбор модели, голос ответов и стиль будут доступны при следующем запуске.')
        elif result and d.recipe: self.replay(d.recipe)
    def replay(self,r):
        self.cancel(); self.stopWatch()
        if not self.target or r['app'].casefold()!=self.target['exe'].casefold():
            self.setStatus('Выбери нужное окно','Сценарий записан для '+r['app']+'. Подключи эту программу.'); return
        self.state='planning'; flag=self.stopflag; target=self.target
        def prepare():
            try:
                if not recipes.allowed_target(target['title']): raise ValueError('Окно требует ручного управления.')
                box=context(target); items=desktop.observe(target['hwnd'])
                ops=recipes.validate_replay(r['steps'],items,box[2:])
                for a in ops: a['recipe']=True
                self.eventIn.emit(flag,'plan',(ops,items,box,target,r['name'],[],False))
            except Exception as e: self.eventIn.emit(flag,'error',str(e) if isinstance(e,ValueError) else 'Кнопки или окно изменились.')
        background(prepare)
    def route(self,text,plan_one,ordered):
        if self.modal or self.recording: return True
        s=normalized(text)
        if s in ('включи зрение','выключи зрение','отключи зрение'):
            if not self.target: self.setStatus('Зрение','Сначала выбери окно.'); return True
            if s.startswith('включи')!=(self.watching is not None): self.toggleWatch()
            return True
        if s.startswith('сценарий '):
            r=next((x for x in self.memory.data['recipes'] if normalized(x['name'])==s[9:]),None)
            if r: self.replay(r)
            else: self.setStatus('Нет такого сценария','Загляни в «Память» или покажи новую последовательность через «Обучить».')
            return True
        m=re.match(r'^(кодекс|codex|гермес|hermes)[, :]+(.+)',text,re.I)
        if m:
            self.agent('codex' if m[1].casefold() in ('кодекс','codex') else 'hermes',m[2]); return True
        try: groups=scoped(text)
        except ValueError as ex: self.setStatus('Окна',str(ex)); return True
        if not groups: return False
        if len(groups)==1:
            i,cmd=groups[0]
            self.jump(i,True)
            if cmd and self.selected==i and self.target: self.submit(cmd)
            return True
        self.stopWatch()
        self.state='planning'; flag=self.stopflag; saved=list(self.windows3)
        self.setStatus('Несколько окон','Проверяю шаги в выбранных приложениях…')
        def prepare():
            try:
                ops=[]
                for n,cmd in groups:
                    target=saved[n]; box=context(target); items=ordered(target['hwnd'])
                    tasks=plan_one(cmd,items,box[2:])
                    for a in tasks:
                        if a['op'] not in ('click','double','type','key','scroll'):
                            raise ValueError('В плане с несколькими окнами доступны клики, ввод, клавиши и прокрутка.')
                        if len(ops)>=8: raise ValueError('Доступно до 8 шагов в одном плане.')
                        a['scope']=(n,target,box); ops.append(a)
                self.eventIn.emit(flag,'plan',(ops,[],None,None,text,[],False))
            except Exception as e:
                self.eventIn.emit(flag,'error',str(e) if isinstance(e,(desktop.SafetyError,ValueError)) else 'Проверь доступность каждого окна.')
        background(prepare)
        return True
