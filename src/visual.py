import io, ctypes, time, sys, os
import win32gui, win32ui
from PIL import Image
from PySide6.QtCore import Qt, QByteArray, QPoint, QPointF, QRect, QRectF, QSize, QTimer, Signal
from PySide6.QtGui import QFont, QColor, QPen, QPainter, QPainterPath, QIcon, QPixmap, QImage, QLinearGradient
from PySide6.QtWidgets import QWidget, QApplication, QPushButton, QLabel, QFrame, QHBoxLayout, QVBoxLayout, QLineEdit
from PySide6.QtSvg import QSvgRenderer
from brain import ROOT

MINT='#8ef6c5'
INK='#10151c'
DIM='#a5afc0'
ICONS={
 'eye':'<path d="M2 12q10-15 20 0-10 15-20 0z"/><circle cx="12" cy="12" r="3"/>',
 'book':'<path d="M4 20V4q0-2 2-2h13v20H6q-4-1-1-4h14M9 3v15M13 7h3"/>',
 'record':'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4" fill="currentColor" stroke="none"/>',
 'mic':'<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/>',
 'sound':'<path d="M3 9h4l5-4v14l-5-4H3zM16 8a6 6 0 0 1 0 8M19 5a10 10 0 0 1 0 14"/>',
 'mute':'<path d="M3 9h4l5-4v14l-5-4H3zM16 10l5 5M21 10l-5 5"/>',
 'pick':'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 9h18M7 6.5h.2M10 6.5h.2"/>',
 'send':'<path d="M5 12l7-7 7 7M12 5v15"/>',
 'cross':'<path d="M6 6l12 12M18 6L6 18"/>',
 'minus':'<path d="M5 12h14"/>',
 'expand':'<path d="M5 8l7 7 7-7"/>',
 'stop':'<rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor" />',
 'numbers':'<path d="M10 3L6 21M18 3l-4 18M3 9h18M2 15h18"/>',
 'play':'<path d="M7 4l12 8-12 8z"/>',
 'check':'<path d="M4 13l5 5L20 6"/>',
 'stars':'<path d="M10 4q0 8-8 9 8 1 8 9 1-8 9-9-8-1-9-9zM18 2v6M15 5h6"/>',
 'read':'<path d="M4 5h16M4 10h10M4 15h8M4 20h15"/>',
 'help':'<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 5 2q-2 1-2 3M12 17v.2"/>',
 'unsee':'<path d="M3 3l18 18M9 5a11 11 0 0 1 13 7 12 12 0 0 1-3 4M6 7a13 13 0 0 0-4 5 11 11 0 0 0 14 6"/>',
 'refresh':'<path d="M20 5v6h-6M20 11a8 8 0 1 0-2 7"/>',
 'pause':'<path d="M8 5v14M16 5v14" stroke-width="4"/>',
}
def icon(key,color='#dfe6f3',s=20):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" stroke="{color}" fill="none" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">{ICONS[key].replace("currentColor",color)}</svg>'
    pix=QPixmap(s*3,s*3); pix.fill(Qt.transparent)
    p=QPainter(pix); QSvgRenderer(QByteArray(svg.encode())).render(p); p.end()
    return QIcon(pix)

def logo(size=96):
    im=QPixmap(size,size); im.fill(Qt.transparent)
    p=QPainter(im); p.setRenderHint(QPainter.Antialiasing); p.scale(size/100,size/100)
    g=QLinearGradient(0,0,85,100); g.setColorAt(0,QColor('#acffce')); g.setColorAt(1,QColor('#4dd6d0'))
    p.setBrush(g); p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0,0,100,100),29,29)
    p.setPen(QPen(QColor('#112f32'),8,Qt.SolidLine,Qt.RoundCap))
    for x,y,h in [(21,48,13),(35,35,38),(50,20,60),(65,29,37),(79,39,12)]:
        p.drawLine(QPointF(x,y),QPointF(x,y+h))
    p.end(); return im

def btn(text='',glyph=None,tip='',style='soft',col='#dfe6f3',height=36):
    b=QPushButton(text); b.setCursor(Qt.PointingHandCursor); b.setObjectName(style)
    if glyph: b.setIcon(icon(glyph,col)); b.setIconSize(QSize(18,18))
    b.setToolTip(tip); b.setAccessibleName(text or tip)
    b.setFixedHeight(height)
    if not text: b.setFixedWidth(height)
    return b

def label(text='',name='normal'):
    l=QLabel(text); l.setObjectName(name); l.setTextFormat(Qt.PlainText); return l

def row(*args, gap=8):
    line=QHBoxLayout(); line.setContentsMargins(0,0,0,0); line.setSpacing(gap)
    for a in args:
        if isinstance(a,int): line.addStretch(a)
        else: line.addWidget(a)
    return line

STYLES="""
QWidget {font: 14px 'Segoe UI'; color: #eef4fa;}
QFrame#shell, QWidget#demo {background-color: #12171f;}
QFrame#shell {border-radius: 22px; border: 1px solid #37414f;}
QFrame#compose {border: 1px solid #39485a; background: #1b222e; border-radius: 16px;}
QFrame#compose[hot="true"] {border-color:#86e5ba;}
QFrame#card {background-color:#1b222e; border-radius:14px;}
QLabel#brand {font: 700 22px 'Segoe UI'; color:#f6fafc;}
QLabel#small {font: 12px 'Segoe UI'; color:#aab7ca;}
QLabel#hint {font: 13px 'Segoe UI'; color:#b9c5d6;}
QLabel#green {font: 600 12px 'Segoe UI'; color:#8ef6c5;}
QLabel#purple {font: 600 12px 'Segoe UI'; color:#cbbaff;}
QLabel#title {font: 600 18px 'Segoe UI';}
QLabel#hero {font: 700 30px 'Segoe UI';}
QPushButton {font: 600 13px 'Segoe UI'; padding: 0 11px; background: #232c38; border:none; border-radius: 11px;}
QPushButton:hover {background:#334254;}
QPushButton:pressed {background:#445267;}
QPushButton:disabled {background:#1b222d;color:#707e8f;}
QPushButton#flat {background: transparent; padding: 0; color:#b8c5d6;}
QPushButton#flat:hover {background:#26303f; color: white;}
QPushButton#primary {background:#8ef6c5; color:#10221e;}
QPushButton#primary:hover {background:#aeffdb;}
QPushButton#primary:pressed {background:#57cac0;}
QPushButton#danger {background:#3a232c; color:#ffb1b8; padding:0 10px;}
QPushButton#danger:hover {background:#60323b;}
QPushButton#mic {padding:0; border-radius:11px;background:#303e4d;}
QPushButton#mic:hover {background:#3b4d60;}
QPushButton#mic:checked {background:#bb455a;}
QPushButton#ai {color:#d8caff;background:#30293f;}
QPushButton#ai:hover {background:#42365a;}
QPushButton#ai:disabled {background:#202631;color:#8490a2;}
QPushButton#target {text-align:left;background:#1f2935;padding:0 13px;font:600 14px 'Segoe UI';}
QPushButton#target:hover {background:#2c3949;}
QPushButton#slot {padding:0 6px; background:#1b222c; color:#a0aec0; border-radius:9px; font-size:12px;}
QPushButton#slot:hover {background:#2a3848;}
QPushButton#slot[chosen="true"], QPushButton#toggle:checked {background:#203f39; color:#91ffd4; border:1px solid #366358;}
QPushButton#strip {background:#203f39; color:#b6ffe3; font:12px 'Segoe UI';text-align:left;border-radius:7px;}
QPushButton#strip:hover {background:#2f5b50;}
QLineEdit {color: #f7fafc; background:#1b222e; border:none; border-radius:10px; padding:8px; selection-background-color:#336957; font-size:15px;}
QToolTip {color:#f2f4fc; background:#263343; padding:6px; border:1px solid #44546a}
QMenu {background:#202a38;border:1px solid #445369;border-radius:8px;padding:5px;}
QMenu::item {padding:8px 18px;border-radius:5px;}
QMenu::item:selected {background:#375949;}
QScrollArea {border: none; background: transparent;}
QScrollBar:vertical {width:6px;background:transparent;}
QScrollBar::handle:vertical {background:#465367;border-radius:3px;min-height:20px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
"""
def capture(hwnd, pid):
    """Use only the selected surface, never a desktop crop. Called on a worker."""
    import desktop
    desktop._validate(hwnd,pid)
    box=desktop.rect(hwnd); w,h=box[2:]
    if w<10 or h<10 or w*h>18000000: raise ValueError('Измени размер окна.')
    raw=win32gui.GetWindowDC(hwnd)
    dc=win32ui.CreateDCFromHandle(raw); buf=dc.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap(); bmp.CreateCompatibleBitmap(dc,w,h)
    old=buf.SelectObject(bmp)
    try:
        if not ctypes.windll.user32.PrintWindow(hwnd,buf.GetSafeHdc(),2):
            raise ValueError('Это приложение не показывает содержимое окна.')
        img=Image.frombuffer('RGB',(w,h),bmp.GetBitmapBits(True),'raw','BGRX',0,1)
    finally:
        buf.SelectObject(old); buf.DeleteDC(); dc.DeleteDC(); win32gui.ReleaseDC(hwnd,raw)
        win32gui.DeleteObject(bmp.GetHandle())
    desktop._validate(hwnd,pid)
    if desktop.rect(hwnd)!=box: raise ValueError('Окно переместилось.')
    img.thumbnail((1050,760),Image.Resampling.BILINEAR)
    if not img.getbbox(): raise ValueError('Окно не отдаёт изображение. Попробуй «Номера».')
    b=io.BytesIO(); img.save(b,'JPEG',quality=86)
    return b.getvalue(),box

class Preview(QWidget):
    tapped=Signal(int,int)
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(130); self.setMaximumHeight(232)
        self.setMouseTracking(True)
        self.clear()
    def clear(self,tip='С чего начнём?',detail='Выбери окно или открой тренажёр'):
        self.frame=None; self.box=None; self.tip=tip; self.detail=detail
        self.setCursor(Qt.ArrowCursor); self.update()
    def setshot(self,shot):
        img,box=shot
        self.frame=QImage.fromData(img); self.box=box; self.setCursor(Qt.CrossCursor); self.update()
    def contentBox(self):
        if not self.frame: return QRect()
        r=QRect(QPoint(),self.frame.size().scaled(self.size()-QSize(6,6),Qt.KeepAspectRatio)); r.moveCenter(self.rect().center()); return r
    def mousePressEvent(self,e):
        r=self.contentBox()
        if e.button()==Qt.LeftButton and r.contains(e.pos()) and self.box:
            self.tapped.emit(int((e.pos().x()-r.x())*self.box[2]/r.width()),int((e.pos().y()-r.y())*self.box[3]/r.height()))
    def paintEvent(self,e):
        p=QPainter(self); p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        path=QPainterPath(); path.addRoundedRect(QRectF(self.rect()),15,15); p.setClipPath(path)
        p.fillRect(self.rect(),QColor('#0b1017'))
        if self.frame:
            p.drawImage(self.contentBox(),self.frame)
        else:
            c=self.width()/2; y=self.height()/2
            for x1 in range(10,self.width(),16):
                for y1 in range(10,self.height(),16):
                    p.setPen(QColor('#27323d')); p.drawPoint(x1,y1)
            p.setPen(Qt.NoPen)
            for i,h in enumerate([6,10,18,8,22,32,14,30,50,24,44,32,13,22,7,18,10,6]):
                p.setBrush(QColor.fromHsv(150+i*2,93+i*2,218+int(35*(1-abs(i-9)/10))))
                p.drawRoundedRect(QRectF(c+(i-8.5)*7-2,y-31-h/2,4,h),2,2)
            p.setFont(QFont('Segoe UI',12,QFont.DemiBold)); p.setPen(QColor('#e3edf6'))
            p.drawText(QRectF(1,y+2,self.width()-2,26),Qt.AlignCenter,self.tip)
            p.setFont(QFont('Segoe UI',10)); p.setPen(QColor('#adb9c8'))
            p.drawText(QRectF(1,y+30,self.width()-2,25),Qt.AlignCenter,self.detail)
        p.end()

class Mark(QWidget):
    """Single translucent non-activating always-on-top annotation."""
    def __init__(self):
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowTransparentForInput|Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.timeout.connect(self.hide)
    def display(self,box,marks,numbered=False,duration=5000):
        self.hide(); self.marks=marks; self.numbered=numbered
        self.setGeometry(0,0,1,1); self.show()
        import win32con as wc
        win32gui.SetWindowPos(int(self.winId()),wc.HWND_TOPMOST,*box,wc.SWP_NOACTIVATE|wc.SWP_SHOWWINDOW)
        self.update(); self.timer.start(duration)
    def paintEvent(self,e):
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        d=self.devicePixelRatioF()
        used=[]
        for i,r in enumerate(self.marks[:80]):
            x=r['x']/d; y=r['y']/d
            p.setFont(QFont('Segoe UI',10,QFont.Bold)); p.setBrush(QColor(13,40,36,235)); p.setPen(QPen(QColor('#73ffc4'),2))
            if self.numbered:
                a=QRectF(max(2,min(x-14,self.width()-32)),max(2,min(y-12,self.height()-26)),29,23)
                for _ in range(7):
                    if any(a.intersects(b) for b in used): a.translate(0,24)
                if a.bottom()>self.height()-2: continue
                used.append(a)
                p.drawLine(QPointF(x,y),a.center()); p.drawRoundedRect(a,7,7)
                p.setPen(QColor('white')); p.drawText(a,Qt.AlignCenter,str(i+1))
            else:
                w,h=max(32,r.get('w',42)/d+6),max(32,r.get('h',42)/d+6)
                a=QRectF(x-w/2,y-h/2,w,h)
                shape=r.get('shape','box')
                def outline():
                    if shape=='circle': p.drawEllipse(a.adjusted(-7,-6,7,6))
                    else: p.drawRoundedRect(a,9,9)
                p.setPen(QPen(QColor('#11332d'),6)); p.setBrush(QColor(120,250,186,45)); outline()
                p.setPen(QPen(QColor(MINT),3)); outline()
                if shape=='arrow':
                    # Keep the arrow within the selected surface, even near its corners.
                    dx=1 if x<self.width()/2 else -1
                    dy=1 if y<self.height()/2 else -1
                    tip=QPointF(x+dx*4,y+dy*4)
                    for color,sz in [('#10342a',9),(MINT,5)]:
                        p.setPen(QPen(QColor(color),sz,Qt.SolidLine,Qt.RoundCap))
                        p.drawLine(tip,tip+QPointF(dx*62,dy*62))
                        p.drawLine(tip,tip+QPointF(dx*21,0))
                        p.drawLine(tip,tip+QPointF(0,dy*21))
                text=p.fontMetrics().elidedText(r.get('label','Здесь'),Qt.ElideRight,min(300,max(30,self.width()-48)))
                tw=p.fontMetrics().horizontalAdvance(text)+24
                bubble=QRectF(max(3,min(x-tw/2,self.width()-tw-3)),max(3,min(self.height()-35,a.top()-39 if a.top()>43 else a.bottom()+9)),tw,30)
                p.setPen(Qt.NoPen); p.setBrush(QColor('#123d34')); p.drawRoundedRect(bubble,9,9)
                p.setPen(QColor('#dbfff1')); p.drawText(bubble,Qt.AlignCenter,text)
        p.end()
