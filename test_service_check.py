"""Offline service diagnostics; uses loopback fixtures and a temporary library."""
import sys,os,time,ctypes,threading,tempfile,traceback,json
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        payload={'models':[{'name':'qwen-test'},{'name':'qwen-test'},{'name':'bge-m3'}]} if self.path=='/api/tags' else {'data':[{'id':'test-chat'}]}
        self.send_response(200);self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

def run(root):
    os.environ['LINSHU_TEST_ROOT']=str(root)
    import ai_model_center as m,service_check as s,engines as e,frame_capture
    with patch.dict(os.environ,OLLAMA_HOST=''),patch.object(s,'running',return_value=False):
        with patch.object(e,'request',side_effect=ConnectionRefusedError()),patch.object(s,'find_ollama',return_value=None):
            assert s.check(11434,'Ollama').state=='missing'
            assert s.check(10001,'Ollama').state=='port'
            assert s.check(8000,'OpenAI 兼容').state=='port'
            with patch.dict(os.environ,OLLAMA_HOST='localhost:11555'):
                assert s.check(11434,'Ollama').state=='port'
        for ex,state in [(TimeoutError(),'timeout'),(e.HTTPStatusError(401,b'private'),'auth'),(e.HTTPStatusError(404,b''),'protocol'),(e.HTTPStatusError(500,b''),'http'),(ValueError(),'protocol')]:
            with patch.object(e,'request',side_effect=ex):
                result=s.check(11434,'Ollama')
                assert result.state==state and 'private' not in result.hint
        for val,state in [({'models':[]},'empty'),({},'protocol'),({'models':[{}]},'protocol')]:
            with patch.object(e,'request',return_value=val):assert s.check(11434,'Ollama').state==state
        with patch.object(s,'find_ollama',return_value=root/'ollama.exe'),patch.object(s.subprocess,'Popen') as proc:
            with patch.object(e,'request',side_effect=[ConnectionRefusedError(),{'models':[]}]): 
                assert s.start(11434,'Ollama','',threading.Event(),print).state=='empty'
                assert proc.call_args.args[0]==[str(root/'ollama.exe'),'serve']
                assert proc.call_args.kwargs['env']['OLLAMA_HOST']==e.HOST+':11434'
            with patch.object(e,'request',return_value={'models':[]}):
                assert s.start(11434,'Ollama','',threading.Event(),print).state=='empty' and proc.call_count==1
    print('OK: refusal, mismatch, timeout, auth, HTTP, empty, malformed, mocked launch and race guard')
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=m.App.start_watch=lambda self:None
    a=m.App()
    errors=[]
    a.report_callback_exception=lambda *e:errors.append(''.join(traceback.format_exception(*e)))
    def wait(ms=170):
        v=m.tk.BooleanVar(a,False)
        a.after(ms,lambda:v.set(True))
        a.wait_variable(v)
        if errors:raise AssertionError(errors[0])
    def finish():
        for _ in range(100):
            if not page.busy:break
            wait(85)
        wait()
        assert not page.busy and not page.error,page.error
    def click(k):
        c=page.canvas
        t=next((t for t in c.targets if t[4]==k),None)
        assert t,(k,[t[4] for t in c.targets])
        x,y,r,b=t[:4]
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):c.event_generate(event,x=(x+r)//2,y=(y+b)//2)
        wait()
    def snap(name):
        if '--shots' in sys.argv:
            Path('temp').mkdir(exist_ok=True)
            frame_capture.render(a,'temp/'+name)
    server=ThreadingHTTPServer((e.HOST,0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        a.geometry('1340x906+30+10')
        wait(400)
        page=a.open_hub('connect')
        wait(320)
        with patch.dict(os.environ,OLLAMA_HOST=''),patch.object(s,'running',return_value=False),patch.object(e,'request',side_effect=ConnectionRefusedError()):
            with patch.object(s,'find_ollama',return_value=None):
                click('probe');finish()
                assert page.diagnosis.state=='missing'
                snap('service-missing')
                with patch('webbrowser.open',return_value=True) as op:
                    click('service-download');op.assert_called_once_with(s.DOWNLOAD)
            with patch.object(s,'find_ollama',return_value=root/'ollama.exe'):
                click('probe');finish()
                assert page.diagnosis.state=='stopped'
                snap('service-start')
                with patch.object(s,'start',return_value=s.Result('empty','已连接，暂无可用模型','测试')) as op:
                    click('service-start');finish()
                    op.assert_called_once()
            click('OpenAI 兼容');click('probe');finish()
            assert page.diagnosis.state=='port'
            click('service-edit')
            assert page.port_field.selection_present()
        page.port_value.set('99999');click('probe')
        assert page.diagnosis.state=='invalid'
        page.port_value.set(str(server.server_port))
        click('probe');finish()
        assert page.diagnosis.names==('test-chat',)
        click('Ollama')
        assert not page.remote and page.diagnosis is None
        page.port_field.delete(0,'end');page.port_field.insert(0,str(server.server_port))
        click('probe');finish()
        assert page.diagnosis.names==('qwen-test','bge-m3')
        click('link0');wait(260)
        assert len(a.library.entries)==1
        assert not any(t[4]=='link0' for t in page.canvas.targets)
        wait(2000)
        snap('service-ready')
        a.open_settings();wait(250)
        a.apply_appearance('ocean',persist=False);wait(720)
        a.geometry('880x610+40+20');wait(300)
        page=a.open_hub('connect');wait(250)
        assert m.P.key=='ocean'
        page.port_value.set(str(server.server_port))
        click('probe');finish()
        assert page.port_field.cget('bg')==m.P.FIELD
        snap('service-small')
        page.port_value.set('0');wait()
        assert not page.remote and page.diagnosis is None
        print('OK: download target, start button, inline port edit, localhost Ollama/OpenAI, import, dedup, theme')
    finally:
        server.shutdown();server.server_close()
        a._closing=True;a.destroy()
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as root:run(Path(root))
