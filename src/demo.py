"""A separate process, no files or network. Safe target for the real Windows input path."""
from visual import *

class Trainer(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName('demo')
        self.setWindowTitle('Луч  •  Тренажёр')
        self.setFixedSize(550,500)
        bounds=QApplication.primaryScreen().availableGeometry()
        self.move(max(6,bounds.center().x()-515),max(10,bounds.center().y()-250))
        col=QVBoxLayout(self); col.setContentsMargins(30,26,30,26); col.setSpacing(13)
        col.addWidget(label('ТРЕНАЖЁР     /     ЛУЧ','green'))
        col.addWidget(label('Попробуй команду','hero'))
        desc=label('Попроси Луч показать или нажать одну из кнопок.','hint')
        col.addWidget(desc); col.addSpacing(2)
        blue=btn('Синяя кнопка',height=54); blue.setStyleSheet('background:#4b6de8;color:#fff;font-size:15px;')
        green=btn('Зелёная кнопка',height=54); green.setStyleSheet('background:#2ad596;color:#0b3027;font-size:15px;')
        self.count=0
        blue.clicked.connect(lambda:self.pressed('Синяя'))
        green.clicked.connect(lambda:self.pressed('Зелёная'))
        col.addLayout(row(blue,green,gap=12))
        self.result=label('Жду первого нажатия','hint')
        col.addWidget(self.result)
        col.addSpacing(10)
        col.addWidget(label('Заметка','title'))
        self.entry=QLineEdit(); self.entry.setAccessibleName('Поле заметки')
        self.entry.setPlaceholderText('Поле заметки'); self.entry.setFixedHeight(45)
        add=btn('Добавить',height=45,style='primary'); add.clicked.connect(self.add)
        col.addLayout(row(self.entry,add))
        self.note=label('Заметка появится здесь','small'); self.note.setWordWrap(True); self.note.setFixedHeight(48)
        col.addWidget(self.note)
        col.addStretch()
        clear=btn('Очистить'); clear.clicked.connect(self.reset)
        done=btn('Готово','check'); done.clicked.connect(self.close)
        col.addLayout(row(label('Ничего не сохраняется','small'),1,clear,done))
        self.entry.returnPressed.connect(self.add)

    def pressed(self,name):
        self.count+=1
        self.result.setText(f'{name} кнопка нажата   ·   Всего нажатий {self.count}')
        self.result.setStyleSheet('color:#a7f9d1')
    def add(self):
        if self.entry.text().strip():
            self.note.setText('Записано — '+self.entry.text()[:120])
            self.note.setStyleSheet('color:#a7f9d1;font-size:15px;')
            self.entry.clear()
    def reset(self):
        self.entry.clear(); self.note.setText('Заметка появится здесь')
        self.result.setText('Жду первого нажатия'); self.count=0
