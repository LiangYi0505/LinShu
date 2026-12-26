"""Loopback-only audio adapter. Runs under isolated Python in a voice environment."""
import argparse,io,json,os,wave,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from email.parser import BytesParser
from email.policy import default

def synthesize(model,design,text,req):
    lang=req.get('language') or 'Auto'
    if design:
        desc=req.get('instruct') or req.get('instructions') or '自然温和的女声，语速适中，吐字清晰。'
        if not isinstance(desc,str) or len(desc)>500:raise ValueError('音色描述需为 500 字以内的文本')
        return model.generate_voice_design(text=text,instruct=desc,language=lang)
    return model.generate_custom_voice(text=text,speaker=req.get('voice') or 'serena',language=lang)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--task',choices=['asr','tts'],required=True)
    parser.add_argument('--host',choices=['.'.join(('127','0','0','1'))],required=True)
    parser.add_argument('--model',required=True)
    parser.add_argument('--port',type=int,required=True)
    parser.add_argument('--alias',required=True)
    args=parser.parse_args()
    base=Path(args.model).resolve()
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    if args.task=='tts':
        import torch,numpy as np
        from qwen_tts import Qwen3TTSModel
        if not (base/'model.safetensors').is_file() or not (base/'speech_tokenizer'/'model.safetensors').is_file():
            raise ValueError('需要完整的 Safetensors 权重与语音分词器')
        design=json.loads((base/'config.json').read_text('utf-8-sig')).get('tts_model_type')=='voice_design'
        gpu=torch.cuda.is_available()
        model=Qwen3TTSModel.from_pretrained(str(base),device_map='cuda:0' if gpu else 'cpu',
                 dtype=torch.float16 if gpu else torch.float32,local_files_only=True,use_safetensors=True)
    else:
        from faster_whisper import WhisperModel
        model=WhisperModel(str(base),device='cpu',compute_type='int8',local_files_only=True)
    lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def reply(self,data,status=200):
            binary=isinstance(data,bytes)
            if not binary:data=json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type','audio/wav' if binary else 'application/json')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if self.path=='/health':return self.reply(dict(status='ok',loaded=True))
            if self.path=='/v1/models':return self.reply(dict(data=[dict(id=args.alias,object='model')]))
            self.reply({},404)
        def do_POST(self):
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=25*1024**2:raise ValueError('文件过大或内容为空')
                body=self.rfile.read(length)
                with lock:
                    if self.path=='/v1/audio/speech' and args.task=='tts':
                        req=json.loads(body)
                        text=req['input']
                        if not isinstance(text,str) or not 1<=len(text)<=2000:raise ValueError('文本长度超出范围')
                        wavs,sr=synthesize(model,design,text,req)
                        audio=io.BytesIO()
                        with wave.open(audio,'wb') as f:
                            f.setparams((1,2,int(sr),0,'NONE',''))
                            f.writeframes((np.clip(np.asarray(wavs[0]),-1,1)*32767).astype('<i2').tobytes())
                        return self.reply(audio.getvalue())
                    if self.path=='/v1/audio/transcriptions' and args.task=='asr':
                        ct=self.headers.get('Content-Type','')
                        if ct.startswith('multipart/'):
                            msg=BytesParser(policy=default).parsebytes(('Content-Type: '+ct+'\r\n\r\n').encode()+body)
                            body=next(i.get_payload(decode=True) for i in msg.iter_parts() if i.get_param('name',header='content-disposition')=='file')
                        parts,info=model.transcribe(io.BytesIO(body),beam_size=1)
                        return self.reply(dict(text=''.join(s.text for s in parts),language=info.language))
                    self.reply({},404)
            except Exception as exc:self.reply({'error':str(exc)},400)
    ThreadingHTTPServer((args.host,args.port),Handler).serve_forever()
if __name__=='__main__':main()
