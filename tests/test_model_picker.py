"""Offline data tests. Run directly with --preview for an isolated Tk rendering check."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import unittest

import model_picker as mp


def library():
    specs = {}
    runtime = {}
    for key,port in [('qwen35',8894),('ollama-qwen25',11434),('embedding',8891),
                     ('qwen3_embedding_4b_w4a16',8891),('reranker',8890),('qwen3_reranker_0_6b',8890)]:
        specs[key] = NS(port=port,name=key,command=key!='ollama-qwen25')
        runtime[key] = NS(state='stopped',adopted=False)
    specs['ollama-qwen25'].name='qwen2.5:7b'
    return NS(specs=specs,runtimes=runtime,manager=NS(phase={}),library=NS(entries={}))


class Tests(unittest.TestCase):
    def test_no_guessing_from_port(self):
        app=library()
        app.runtimes['embedding'].state='running'
        self.assertEqual(mp.model(app,'embedding','a').status,'运行中')
        self.assertEqual(mp.model(app,'qwen3_embedding_4b_w4a16','b').status,'未启动')
        self.assertEqual(mp.model(app,'ollama-qwen25','c').status,'未连接')

    def test_filter(self):
        rows=[mp.Row('a','DreamShaper 8','奇幻插画','需下载 1.99 GB'),mp.Row('b','Other','写实')]
        self.assertEqual(mp.matches(rows,'Dream 奇幻 gb'),rows[:1])
        self.assertEqual(mp.matches(rows,'  '),rows)
        self.assertFalse(mp.matches(rows,'不存在'))

    def test_drawing_simple_and_full(self):
        from drawing.panel import Drawing
        from drawing import catalog
        from unittest.mock import patch
        art=NS(app=NS(simple=True),busy=False,external=None,workflow=None,card={'key':'sd15'},
               storage=NS(missing=lambda card:0 if card['key']=='sdxl' else 100))
        with patch.object(mp,'show') as show:
            Drawing.select_model(art)
            keys=[r.key for r in show.call_args.args[3]]
            self.assertIn(('model','sdxl'),keys)
            self.assertIn(('model','sd15'),keys)
            self.assertIn(('all',None),[r.key for r in show.call_args.args[6]])
            Drawing.select_model(art,True)
            self.assertEqual({r.key[1] for r in show.call_args.args[3] if r.key[0]=='model'},set(catalog.IMAGES))


def preview():
    import tkinter as tk
    import studio, themes, frame_capture, recognize, retrieval_panel
    from drawing.panel import Drawing
    from PIL import Image
    from themes import palette as P
    out=Path('temp')
    out.mkdir(exist_ok=True)
    themes.activate('sky','auto')
    root=tk.Tk()
    root.overrideredirect(True)
    root.geometry('600x700+24+24')
    root.__dict__.update(vars(library()))
    root.simple=True
    root.hide_hint=root.hint=Mock()
    def paint(c):
        for key in ['model','rag-rank','rag-embed','draw-model']:
            c.hit(24,10,448,42,key,None)
    p=studio.Page(root,paint)
    p.pack(fill='both',expand=True)
    p.key='qwen35'
    p.kind=recognize.CHAT
    p.opts={p.kind:['qwen35','ollama-qwen25']}
    p.choose=Mock()
    root.update()
    root.focus_force()
    root.update()
    p.canvas.draw()
    def check():
        root.update()
        m=p._popup_menu
        assert m and m.winfo_ismapped() and m.grab_current() is m
        m.draw()
        root.update()
        return m
    def snap(label):
        m=check()
        img=frame_capture.render(root,str(out/'picker-test'))
        x,y=m.winfo_x(),m.winfo_y()
        return img.crop((x-8,y-8,x+m.winfo_width()+8,y+m.winfo_height()+8))
    def click(m,index):
        t=next(t for t in m.targets if t[4]==index)
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
            m.event_generate(event,x=t[0]+30,y=t[1]+12)
        root.update()
    try:
        studio.Lab.pick(p)
        chat=snap('chat')
        m=p._popup_menu
        m.event_generate('<Down>')
        m.event_generate('<Return>')
        root.update()
        p.choose.assert_called_once_with('ollama-qwen25')
        assert p._popup_menu is None and root.grab_current() is None
        owner=NS(name=lambda k:studio.label(root,k),models=lambda t:
                 ['qwen3_reranker_0_6b','reranker'] if t==recognize.RANK else ['qwen3_embedding_4b_w4a16','embedding'])
        s=NS(app=root,page=p,owner=owner,rank='qwen3_reranker_0_6b',embed='qwen3_embedding_4b_w4a16',reset=Mock())
        retrieval_panel.Search.pick(s,'rank')
        rank=snap('rank')
        click(p._popup_menu,0)
        assert s.rank is None
        retrieval_panel.Search.pick(s,'embed')
        snap('embed').save(out/'picker-embed.png')
        m=check()
        m.event_generate('<ButtonPress-1>',x=-4,y=4)
        root.update()
        assert p._popup_menu is None
        p.card={'key':'sd15'}
        p.busy=False
        p.workflow=p.external=None
        p.storage=NS(missing=lambda card:0 if card['key']=='sd15' else sum(f['size'] for f in card['files']))
        p.select_model=lambda more=False:Drawing.select_model(p,more)
        p.select_model()
        art=snap('art')
        click(p._popup_menu,4)
        m=check()
        assert m.search
        m.search.insert(0,'奇幻')
        root.update()
        assert [r.key for r in m.visible]==[('model','dream8')]
        m.search.event_generate('<Escape>')
        root.update()
        assert p._popup_menu is None and root.grab_current() is None
        p.select_model(True)
        m=check()
        m.event_generate('<MouseWheel>',delta=-120)
        assert m.first==1
        m.event_generate('<ButtonPress-1>',x=m.w-5,y=m.header+6)
        m.event_generate('<B1-Motion>',x=m.w-5,y=m.h-2)
        m.event_generate('<ButtonRelease-1>',x=m.w-5,y=m.h-2)
        assert m.first==len(m.rows)-m.count
        m.search.insert(0,'missing test value')
        m.search.event_generate('<Return>')
        assert p._popup_menu is m and not m.visible
        m.search.delete(0,'end')
        m.search.insert(0,'Dream')
        m.search.event_generate('<Return>')
        root.update()
        p.choose.assert_called_with('dream8')
        assert not root.grab_current()
        gap=8
        sheet=Image.new('RGB',(chat.width+art.width+gap,max(art.height,chat.height+rank.height+gap)),P.BASE)
        sheet.paste(chat,(0,0))
        sheet.paste(rank,(0,chat.height+gap))
        sheet.paste(art,(chat.width+gap,0))
        sheet.save(out/'model-picker.png')
        themes.activate('pine','auto')
        p.canvas.configure(bg=P.BASE)
        p.select_model(True)
        snap('full').save(out/'picker-dark.png')
        p.destroy()
        assert root.grab_current() is None
        print('Picker UI OK')
    finally:
        root.destroy()


if __name__=='__main__':
    if '--preview' in sys.argv:preview()
    else:unittest.main()
