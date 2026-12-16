import sys,threading, pathlib
sys.path.insert(0,str(pathlib.Path(__file__).parent/'src'))
import bridges, brain, hermes_support
b=brain.Brain('9B')
try:
    for skill in hermes_support.PROFILES:
        q=hermes_support.local_query(skill,'На встрече решили, что Анна подготовит макет к 24 декабря. Бюджет пока не согласован.')
        ans=bridges.ask('hermes',q,threading.Event(),brain=b)
        print(skill,ans[:400],flush=True)
        assert '24' in ans and 'Анн' in ans
finally:
    b.stop()
