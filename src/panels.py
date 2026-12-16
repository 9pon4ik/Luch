"""Windows for reviewing data, agent prompts and saved click sequences."""
from PySide6.QtWidgets import QDialog,QComboBox,QListWidget,QPlainTextEdit,QCheckBox,QMessageBox
from visual import *
import brain, bridges, recipes, hermes_support

DIALOG="""
QDialog {background:#12171f;}
QPlainTextEdit, QListWidget {background:#1b2430;border:1px solid #374255;border-radius:12px;padding:8px;}
QListWidget::item {padding:5px;border-radius:6px;}
QListWidget::item:selected {color:#b5ffe1;background:#284d47;}
QComboBox {background:#233143;border-radius:8px;padding:6px;}
QComboBox QAbstractItemView {background:#233143;selection-background-color:#336957;}
QCheckBox {spacing:9px;}
"""
class Panel(QDialog):
    def __init__(self,parent,title):
        super().__init__(parent)
        self.setWindowTitle('Луч 2.0   /   '+title)
        self.setStyleSheet(DIALOG)
        self.setMinimumWidth(440); self.resize(475,470)
        self.col=QVBoxLayout(self); self.col.setContentsMargins(21,19,21,19); self.col.setSpacing(11)
        self.col.addWidget(label(title,'title'))
    def info(self,text,style='hint'):
        out=label(text,style); out.setWordWrap(True); self.col.addWidget(out); return out
    def error(self,message):
        box=QMessageBox(QMessageBox.Warning,'Луч',str(message),QMessageBox.Ok,self)
        box.setTextFormat(Qt.PlainText); box.setStyleSheet('QMessageBox{background:#12171f;}')
        box.exec()

class Agents(Panel):
    def __init__(self,parent,query='',provider=None):
        super().__init__(parent,'Задание для агента')
        self.picker=QComboBox(); self.picker.addItem('Hermes   ·   локально','hermes')
        self.picker.addItem('Codex   ·   OpenAI','codex')
        self.col.addWidget(self.picker)
        self.available=bridges.status()
        self.status=self.info('','green')
        self.description=self.info('')
        self.skill=QComboBox()
        self.skill.addItem('Обычный вопрос без навыка','')
        for key,(title,*_) in hermes_support.PROFILES.items():
            self.skill.addItem(title,key)
        self.col.addWidget(self.skill)
        self.input=QPlainTextEdit(); self.input.setPlaceholderText('Например, напиши функцию на Python и три теста к ней.')
        self.input.setPlainText(query); self.col.addWidget(self.input,1)
        self.info('Проверь текст перед отправкой. Кадры окна, запись голоса и память «Луча» к запросу не добавляются.','small')
        self.go=btn('Отправить',style='primary',height=39)
        self.cancel=btn('Отмена',height=39)
        self.col.addLayout(row(self.cancel,self.go))
        self.cancel.clicked.connect(self.reject); self.go.clicked.connect(self.validate)
        self.picker.currentIndexChanged.connect(self.changed)
        self.picker.setCurrentIndex(1 if provider=='codex' else 0); self.changed()
        self.input.setFocus()
    def changed(self):
        agent=self.picker.currentData()
        self.skill.setVisible(agent=='hermes')
        self.status.setText(self.available[agent])
        if agent=='codex':
            self.description.setText('Текст уйдёт в отдельный запрос Codex через твой аккаунт OpenAI. Может расходоваться лимит. Результат появится в панели, файлы проекта не изменятся.')
            self.go.setText('Отправить в Codex')
        else:
            self.description.setText('Hermes работает с моделью «Луча» на этом ПК. Для разбора текста можно подключить рекомендации из установленного навыка Hermes-Qwen.')
            self.go.setText('Спросить Hermes')
    def validate(self):
        if not 1<=len(self.input.toPlainText().strip())<=2000:
            self.error('Введи задание длиной до 2 000 символов.'); return
        self.accept()

class Recall(Panel):
    def __init__(self,parent):
        super().__init__(parent,'Память и сценарии')
        self.owner=parent; data=parent.memory.data
        self.resize(495,min(650,self.screen().availableGeometry().height()-48))
        self.info('Здесь сохраняется только то, что ты выбрал. Файл памяти защищён учётной записью Windows.','small')
        self.info('Как отвечать локальной модели','green')
        self.styleText=QPlainTextEdit(); self.styleText.setPlainText(data['style']); self.styleText.setMaximumHeight(76)
        self.styleText.setPlaceholderText('Например, отвечай в двух строках, обращайся ко мне на «ты».')
        self.col.addWidget(self.styleText)
        self.say=QCheckBox('Озвучивать ответы'); self.say.setChecked(parent.sound)
        self.model=QComboBox()
        for key in brain.MODELS:
            if brain.available(key): self.model.addItem('Модель '+key,key)
        self.model.setCurrentIndex(max(0,self.model.findData(parent.brain.model)))
        self.speed=QComboBox()
        for p,key in [(0.5,'0,5×'),(1,'1×'),(2,'2×')]: self.speed.addItem(key,p)
        self.speed.setCurrentIndex(self.speed.findData(parent.pace))
        self.col.addLayout(row(self.say,1,self.model,self.speed))
        store=btn('Сохранить настройки',style='primary'); store.clicked.connect(self.save)
        self.col.addWidget(store)
        self.info('Мои сценарии','green')
        self.list=QListWidget(); self.list.setMinimumHeight(72)
        self.col.addWidget(self.list,1)
        self.detail=self.info('','hint'); self.detail.setMaximumHeight(70)
        self.removeButton=btn('Удалить',style='danger')
        self.replay=btn('Открыть план','play')
        end=btn('Закрыть'); end.clicked.connect(self.reject)
        self.removeButton.clicked.connect(self.remove); self.replay.clicked.connect(self.use)
        self.col.addLayout(row(self.removeButton,self.replay,1,end))
        self.list.currentRowChanged.connect(self.selected); self.reload()
        self.recipe=None
    def reload(self):
        self.list.clear()
        for r in self.owner.memory.data['recipes']: self.list.addItem(r['name']+'   ·   '+r['app'])
        if self.list.count(): self.list.setCurrentRow(0)
        else: self.selected(-1)
    def selected(self,i):
        self.removeButton.setEnabled(i>=0); self.replay.setEnabled(i>=0)
        self.detail.setText(' → '.join(self.owner.memory.data['recipes'][i]['steps']) if i>=0 else
                            'Сценариев пока нет. Открой окно и выбери «Обучить».')
    def save(self):
        try:
            self.owner.memory.update(voice=self.say.isChecked(),style=self.styleText.toPlainText(),
              model=self.model.currentData() or '2B',pace=self.speed.currentData())
            self.owner.applyPrefs(); self.done(2)
        except ValueError as e: self.error(e)
    def remove(self):
        i=self.list.currentRow()
        if i<0: return
        rows=list(self.owner.memory.data['recipes'])
        if self.removeButton.text()!='Точно удалить?':
            self.removeButton.setText('Точно удалить?')
            self.list.setDisabled(True); self.replay.setDisabled(True)
            QTimer.singleShot(4000,self.resetRemove)
            return
        try:
            rows.pop(i); self.owner.memory.update(recipes=rows); self.resetRemove(); self.reload()
        except ValueError as e: self.error(e)
    def resetRemove(self):
        self.removeButton.setText('Удалить')
        self.list.setEnabled(True); self.selected(self.list.currentRow())
    def use(self):
        i=self.list.currentRow()
        if i>=0:
            self.recipe=self.owner.memory.data['recipes'][i]; self.accept()

class Lesson(Panel):
    def __init__(self,parent,cmds,names,target):
        super().__init__(parent,'Сохранить показанные действия')
        self.resize(480,514)
        self.steps=list(cmds); self.program=target['exe']
        self.info('Проверь порядок нажатий. Если быстрый щелчок пропущен, выбери кнопку из списка и добавь её вручную.','hint')
        self.name=QLineEdit(); self.name.setMaxLength(40); self.name.setPlaceholderText('Имя сценария, например Два цвета')
        self.col.addWidget(self.name)
        self.info('Доступные кнопки    ·    '+self.program,'green')
        self.names=QComboBox(); self.names.addItems(names); self.names.setMinimumWidth(210)
        plus=btn('Добавить шаг'); plus.setEnabled(bool(names)); plus.clicked.connect(self.add)
        self.col.addLayout(row(self.names,plus))
        self.list=QListWidget(); self.col.addWidget(self.list,1)
        self.less=btn('Убрать последний')
        self.less.clicked.connect(self.undo)
        self.count=label('','small')
        self.col.addLayout(row(self.less,1,self.count))
        save=btn('Сохранить',style='primary',height=40); save.clicked.connect(self.store)
        no=btn('Отмена',height=40); no.clicked.connect(self.reject)
        self.col.addLayout(row(no,save)); self.redraw(); self.name.setFocus()
    def redraw(self):
        self.list.clear()
        self.list.addItems([str(i+1)+'.  '+s for i,s in enumerate(self.steps)])
        self.count.setText(str(len(self.steps))+' из 8 шагов')
        self.less.setEnabled(bool(self.steps))
    def add(self):
        if len(self.steps)==8: self.error('В одном сценарии можно сохранить восемь нажатий.'); return
        self.steps.append('Нажми '+self.names.currentText()); self.redraw()
    def undo(self):
        if self.steps: self.steps.pop(); self.redraw()
    def store(self):
        try:
            recipes.validate_commands(self.steps)
            mem=self.parent().memory
            mem.update(recipes=[*mem.data['recipes'],dict(name=self.name.text(),steps=self.steps,app=self.program)])
            self.accept()
        except ValueError as e: self.error(e)

class Response(Panel):
    def __init__(self,parent,title,text):
        super().__init__(parent,title)
        self.resize(700,545)
        out=QPlainTextEdit(text); out.setReadOnly(True); self.col.addWidget(out,1)
        self.info('Выдели нужный фрагмент и скопируй его сочетанием Ctrl+C.','small')
        end=btn('Закрыть'); end.clicked.connect(self.accept); self.col.addWidget(end)
