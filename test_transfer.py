import runpy
from types import SimpleNamespace
m=runpy.run_path("Spotify-Free.py")
transfer=m["transfer"]
Stop=m["Stop"]
class Fake:
    def matches(self,title,urls,likes):
        return False
    def __init__(self,fail=None):
        self.fail=fail
        self.created=[]
        self.batches=[]
        self.liked=False
        self.cleaned=[]
    def cleanup(self,title,n):
        assert self.liked and title==self.active and n==201
        self.cleaned.append(title)
    def create(self,title):
        self.created.append(title)
        self.active=title
        self.n=0
        if self.fail=="create": raise Stop
    def append(self,title,offset,batch):
        assert self.active==title and offset==self.n
        if self.fail=="paste" and offset==100: raise Stop
        self.n+=len(batch)
        self.batches.append(len(batch))
        if self.fail=="partial": raise Stop
    def like(self,title,n):
        assert n==201 and self.active==title
        if self.fail=="like": raise Stop
        self.liked=True
    def wait(self,test,*args):
        if not test(): raise Stop
    def count(self,title):
        return self.n if self.active==title else None
for fail in ("create","paste","partial","like",None):
    app=SimpleNamespace(jobs=[("likes",list(range(201)),0,True),("p",["song"],0,False),("empty",[],0,False)],progress={},show=lambda:None,record=lambda:None)
    d=Fake(fail)
    try: transfer(app,d)
    except Stop: assert fail
    else: assert not fail
    if fail: assert not d.cleaned
    if fail=="partial":
        try: transfer(app,d)
        except Stop: assert d.batches==[100] and app.progress["0"]==0
        else: raise AssertionError
        continue
    d.fail=None
    transfer(app,d)
    transfer(app,d)
    assert d.batches==[100,100,1,1] and d.created[1:]==["p","empty"] and d.liked
    assert d.created[0].startswith("likes ") and d.cleaned==d.created[:1]
    assert app.progress==dict.fromkeys("012","done")
print("Auto tests passed")

