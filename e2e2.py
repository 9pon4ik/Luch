"""Exercise two newly spawned, disposable demo windows. No other targets."""
import pathlib,sys,tempfile
sys.path.insert(0,str(pathlib.Path(__file__).parent/'src'))
from main import *
from sessions import Memory
import panels
app=QApplication(['test']); app.setStyle('Fusion'); app.setStyleSheet(STYLES)
w=Assistant(); w.show()
test_dir=pathlib.Path(__file__).parent
tmp=tempfile.TemporaryDirectory()
w.memory=Memory(Path(tmp.name)/'synthetic.dat')
def wait(condition,seconds=6):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        app.processEvents()
        if condition(): return True
        time.sleep(.025)
    raise RuntimeError(f'timeout: {w.heading.text()!r} {w.note.toPlainText()!r} {w.state}')
def later(ms):
    t=time.monotonic()+ms/1000; wait(lambda:time.monotonic()>t)
def do(q,until='idle'):
    w.entry.setText(q); w.send.click()
    wait(lambda:w.state==until or w.state=='idle',65)
    later(180); print('COMMAND',q,w.state,w.heading.text(),w.note.toPlainText(),flush=True)
    assert w.state==until and w.heading.text()!='Не получилось'
def shot(name):
    w.grab().save(str(test_dir/(name+'.png')))
h=g=None
try:
    print('Activate only the test panel now',int(w.winId()),flush=True)
    wait(lambda:win32gui.GetForegroundWindow()==int(w.winId()),90)
    w.demo.click(); wait(lambda:w.target and w.target==w.demoTarget,15)
    h=w.target['hwnd']; first=w.target
    wait(lambda:w.screen.box is not None,5)
    print('TRAINER',h,flush=True)
    if '--record' in sys.argv:
        w.teach.click()
        wait(lambda:w.recording and w.recording.count>=2,95)
        print('RECORD',w.recorded,flush=True)
        cmds=w.stopTeaching()
        assert len(cmds)==2
    else:
        cmds=['Нажми Синяя кнопка','Нажми Зелёная кнопка']
    w.memory.update(recipes=[dict(name='Два цвета',app=w.target['exe'],steps=cmds)])
    do('сценарий два цвета','review'); w.approve.click(); wait(lambda:w.state=='idle')
    print(w.heading.text(),w.note.toPlainText(),flush=True); assert w.heading.text()=='Готово'
    later(200)
    assert any('Зелёная кнопка нажата' in el['name'] for el in ordered(h))
    second=subprocess.Popen(appcommand('--demo'),cwd=str(ROOT),creationflags=subprocess.CREATE_NO_WINDOW)
    def trainer2():
        pids={second.pid}|{p.pid for p in psutil.Process(second.pid).children(recursive=True)}
        return next((r for r in desktop.windows() if r['pid'] in pids and 'Тренажёр' in r['title']),None)
    wait(trainer2,12); dest=trainer2(); g=dest['hwnd']
    assert g!=h
    w.choose(dest,1)
    assert w.windows3[:2]==[first,dest]
    do('окно один'); assert w.target==first
    do('Окно один нажми синюю кнопку, затем окно два нажми зелёную кнопку','review')
    shot('multireview')
    w.approve.click();wait(lambda:w.state=='idle'); later(180)
    print('MULTI',w.heading.text(),w.note.toPlainText(),flush=True)
    assert w.heading.text()=='Готово'
    assert any('Синяя кнопка нажата' in el['name'] for el in ordered(h))
    assert any('Зелёная кнопка нажата' in el['name'] for el in ordered(g))
    if '--vision' in sys.argv:
        w.watch.click()
        wait(lambda:w.watchCount or w.watching is None,95)
        print('BASELINE',w.watchCount,w.caption,flush=True)
        assert w.caption
        do('Нажми зелёную кнопку')
        wait(lambda:w.watchCount>=2,45)
        print('NEW',w.watchCount,w.caption,flush=True); shot('afterwatch')
        assert w.caption
        w.watch.click()
    w.halt(); w.accept(); later(150)
    assert all(r is None for r in w.windows3) and not w.micOn and w.watching is None and not w.pending
    print('PASS',flush=True)
finally:
    for hwnd in [h,g]:
        if hwnd and win32gui.IsWindow(hwnd) and 'Тренажёр' in win32gui.GetWindowText(hwnd):
            win32gui.PostMessage(hwnd,wc.WM_CLOSE,0,0)
    w.close();tmp.cleanup()
