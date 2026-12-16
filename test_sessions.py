import sys, tempfile, pathlib, os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'src'))
from sessions import *
from PIL import ImageDraw
from main import *
import panels
app=QApplication(['test']);app.setStyle('Fusion');app.setStyleSheet(STYLES)
def image(n):
    img=Image.new('RGB',(800,480),'white')
    ImageDraw.Draw(img).rectangle((130,100,300,150),fill=n)
    s=io.BytesIO(); img.save(s,'JPEG',quality=90); return s.getvalue()
d=Changes()
assert d.feed(image('blue'),now=1)
assert not d.feed(image('blue'),now=6)
assert not d.feed(image('red'),now=7)
assert d.feed(image('red'),now=8)
assert not d.feed(image('red'),now=23)
assert scoped('окно три')==[(2,'')]
assert scoped('окно 2 нажми синюю кнопку, потом окно 1 нажми зеленую кнопку')==[(1,'нажми синюю кнопку'),(0,'нажми зеленую кнопку')]
assert scoped('напиши окно 1') is None
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/'pref.dat'
    a=Memory(path)
    demo={'name':'Два цвета','steps':['Нажми Синяя кнопка','Нажми Зелёная кнопка'],'app':'Luch2.exe'}
    a.update(model='9B',voice=False,pace=2,style='one short test',recipes=[demo])
    assert b'one short test' not in path.read_bytes()
    b=Memory(path)
    assert a.data==b.data and b.data['style']=='one short test'
    try: b.update(recipes=[{**demo,'steps':['Нажми Удалить']}])
    except ValueError: pass
    else: raise AssertionError('unsafe replay')
    assert Memory(path).data==a.data
    path.write_bytes(b'broken'); assert Memory(path).problem
    w=Assistant(); w.memory=b; w.ensurePolished()
    for name,p in [('recall',panels.Recall(w)),('lesson',panels.Lesson(w,demo['steps'],['Синяя кнопка','Зелёная кнопка'],{'exe':'Luch2.exe'})),('agents',panels.Agents(w,'Задание','codex'))]:
        p.ensurePolished();p.grab().save(str(Path(__file__).parent/(name+'.png')))
    w.grab().save(str(Path(__file__).parent/'v2ui.png'))
    w.close()
print('PASS: preferences, Windows DPAPI, rollback, scoped commands, inactive/change detection, dialogs')
