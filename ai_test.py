import time,threading,sys,io,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'src'))
from brain import Brain,available
from PIL import Image,ImageDraw,ImageFont
im=Image.new('RGB',(640,400),'white')
p=ImageDraw.Draw(im)
p.rectangle((120,120,520,280),fill='#1374ea')
p.text((250,175),'Далее',fill='white',font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',40))
buf=io.BytesIO()
im.save(buf,'JPEG',quality=90)
b=Brain()
print('available',available(),flush=True)
try:
 for q in ['Какого цвета кнопка?', 'Нажми на кнопку для продолжения']:
    t=time.monotonic()
    print(b.ask(q,[{'role':'Button','name':'Далее','x':320,'y':200}],im.size,buf.getvalue(),[],threading.Event()),time.monotonic()-t,flush=True)
finally: b.stop()
