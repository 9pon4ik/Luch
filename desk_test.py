import ctypes
import sys, os, json, time, subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent / "src"))
ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)


def fixture():
    from PySide6.QtWidgets import QApplication,QWidget,QLabel,QLineEdit,QPushButton,QVBoxLayout
    from PySide6.QtCore import QTimer, Qt
    class Widget(QWidget):
        def wheelEvent(self, e):
            self.setWindowTitle("Test fixture wheel" + str(e.angleDelta().y()))
    a = QApplication([])
    w = Widget()
    w.setWindowFlag(Qt.WindowStaysOnTopHint)
    w.setWindowTitle("Test fixture 21")
    w.setGeometry(85,170,445,325)
    layout = QVBoxLayout(w)
    label = QLabel("Локальная проверка Луч")
    field = QLineEdit()
    field.setAccessibleName("Ответ")
    field.textChanged.connect(lambda t:w.setWindowTitle("Test fixture " + t))
    button = QPushButton("Счётчик")
    counter = [0]
    def bump():
        counter[0] += 1
        w.setWindowTitle("Test fixture count" + str(counter[0]))
    button.clicked.connect(bump)
    private = QLineEdit()
    private.setEchoMode(QLineEdit.Password)
    private.setAccessibleName("Пример")
    for sub in (label,field,button,private): layout.addWidget(sub)
    w.show()
    w.raise_()
    w.activateWindow()
    def ready():
        pt=private.mapToGlobal(private.rect().center())
        print(json.dumps([int(w.winId()),pt.x(),pt.y(),os.getpid()]),flush=True)
    QTimer.singleShot(300, ready)
    QTimer.singleShot(40000, a.quit)
    a.exec()

if __name__=="__main__" and "--fixture" in sys.argv:
    fixture()
    raise SystemExit

import desktop as d
proc=subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), __file__,"--fixture"],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
    h,px,py,pid=json.loads(proc.stdout.readline())
    assert d._pid(h)==pid
    print("Selected",d._validate(h,pid),"has focus",d.gui.GetForegroundWindow()==h)
    l,t,w,height=d.rect(h)
    def action(op,**params):
        result=d.execute(h,pid,dict(op=op,**params),lambda: False)
        time.sleep(0.10)
        print(op, result,repr(d.gui.GetWindowText(h)))
    def deny(fn):
        try:
            fn()
        except (ValueError,d.SafetyError) as exc:
            print("Denied",str(exc)); return
        raise AssertionError("Action should have been rejected")
    api=d._Automation()
    rows=api.collect(h,d.rect(h))
    print("Controls",rows)
    rows=d.observe(h)
    assert not any(i["name"]=="Пример" for i in rows)
    by_name={i["name"]:dict(x=i['x'],y=i['y']) for i in rows}
    deny(lambda:action("click",x=-3,y=0))
    deny(lambda:action("scroll",amount=11))
    deny(lambda:action("type",text="Hello\r\n"))
    deny(lambda:action("key",key="win+r"))
    deny(lambda:d.execute(h,pid+1,dict(op="key",key="space"),lambda:False))
    deny(lambda:d.execute(h,pid,dict(op="key",key="space"),lambda:True))
    print("Is foreground",d.gui.GetForegroundWindow()==h)
    if "--wait" in sys.argv:
        for _ in range(600):
            if d.gui.GetForegroundWindow()==h:break
            time.sleep(.05)
        time.sleep(1.0)
    action("click",label="Счётчик",**by_name["Счётчик"])
    assert d.gui.GetWindowText(h)=="Test fixture count1"
    action("double",label="Счётчик",**by_name["Счётчик"])
    assert d.gui.GetWindowText(h)=="Test fixture count3"
    action("click",label="Ответ",**by_name["Ответ"])
    text="Проверка работы тестового поля 851"
    action("type",text=text)
    assert d.gui.GetWindowText(h)=="Test fixture "+text
    action("key", key="ctrl+a")
    action("type",text="Тест")
    assert d.gui.GetWindowText(h)=="Test fixture Тест"
    action("key",key="tab")
    action("key",key="tab")
    deny(lambda:action("type", text="sample"))
    assert d.gui.GetWindowText(h)=="Test fixture Тест"
    deny(lambda:action("click",x=px-l,y=py-t))
    action("scroll",amount=-3)
    assert d.gui.GetWindowText(h)=="Test fixture wheel-360"
    print("All checks OK")
finally:
    if "h" in globals() and d.gui.IsWindow(h) and d._pid(h)==pid:
        d.gui.PostMessage(h,d.wc.WM_CLOSE,0,0)
    proc.wait(3)
