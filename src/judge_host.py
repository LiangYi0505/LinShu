"""Local, CPU-only, keyless classification host for Linshu's pinned classification recipes."""
import argparse,json,math,os,re,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

HOST='.'.join(('127','0','0','1'))
LABELS={'positive':'正面','negative':'负面','neutral':'中性','very positive':'非常正面','very negative':'非常负面',
        'easy':'简单','medium':'中等','hard':'困难','h':'仇恨','h2':'威胁性仇恨','hr':'骚扰','ok':'正常',
        's':'性内容','s3':'未成年人相关性内容','sh':'自伤','v':'暴力','v2':'血腥暴力'}

EMOTIONS={
 'admiration':'钦佩','amusement':'觉得好笑','anger':'愤怒','annoyance':'烦躁','approval':'赞同',
 'caring':'关心','confusion':'困惑','curiosity':'好奇','desire':'渴望','disappointment':'失望',
 'disapproval':'反对','disgust':'厌恶','embarrassment':'尴尬','excitement':'兴奋','fear':'害怕',
 'gratitude':'感激','grief':'悲痛','joy':'开心','love':'喜爱','nervousness':'紧张','optimism':'乐观',
 'pride':'自豪','realization':'恍然大悟','relief':'如释重负','remorse':'懊悔','sadness':'难过',
 'surprise':'惊讶','neutral':'中性'}

def multi_result(labels,logits,thresholds):
    # Independent sigmoid probabilities, not mutually exclusive softmax classes.
    if len(labels)!=len(logits) or not all(math.isfinite(x) for x in logits):
        raise ValueError('多标签输出无效')
    scores={EMOTIONS[k]:1/(1+math.exp(-max(-80,x))) for k,x in zip(labels,logits)}
    hits=[EMOTIONS[k] for k in labels if scores[EMOTIONS[k]]>=thresholds[k]]
    hits.sort(key=scores.get,reverse=True)
    return dict(label=hits[0] if hits else '没有明显情绪',labels=hits,
                confidence=max(scores.values()),scores=scores)

def probs(values):
    if not values or not all(math.isfinite(x) for x in values):raise ValueError('模型输出无效')
    best=max(values)
    weights=[math.exp(x-best) for x in values]
    total=sum(weights)
    return [v/total for v in weights]

class Classifier:
    thresholds=None
    def __init__(self,path,task):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.task=task
        cfg=json.loads((path.parent/'config.json').read_bytes())
        self.labels=[cfg['id2label'][str(i)] for i in range(len(cfg['id2label']))]
        if cfg.get('problem_type')=='multi_label_classification' and set(self.labels)==set(EMOTIONS):
            self.thresholds=json.loads((path.parent/'thresholds.json').read_bytes())
            if task!='fixed' or set(self.thresholds)!=set(EMOTIONS) or not all(
                    type(x) in (float,int) and 0<x<1 for x in self.thresholds.values()):
                raise ValueError('情绪阈值与模型不匹配')
        if task=='choice':
            self.positive=self.labels.index('entailment')
            self.negative=self.labels.index('contradiction' if 'contradiction' in self.labels else 'not_entailment')
        self.tok=Tokenizer.from_file(str(path.parent/'tokenizer.json'))
        self.tok.no_padding()
        self.tok.enable_truncation(max_length=min(512,cfg.get('max_position_embeddings',512)))
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=max(1,min(4,(os.cpu_count() or 2)//2))
        opts.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path),sess_options=opts,providers=['CPUExecutionProvider'])
        self.inputs=[a.name for a in self.session.get_inputs()]

    def logits(self,text,hyp=None):
        import numpy as np
        enc=self.tok.encode(text,hyp)
        tokens={'input_ids':enc.ids,'attention_mask':enc.attention_mask,'token_type_ids':enc.type_ids}
        args={k:np.asarray([tokens[k]],dtype=np.int64) for k in self.inputs}
        scores=self.session.run(None,args)[0][0].tolist()
        if len(scores)!=len(self.labels):raise ValueError('模型与标签数量不一致')
        return scores

    def predict(self,request):
        text=request.get('state')
        if not isinstance(text,str) or not text.strip() or len(text)>16000:raise ValueError('请输入 1 至 16000 字的文本')
        if self.task=='choice':
            options=request['questions']['intent']['criteria']
            if not isinstance(options,dict) or not 2<=len(options)<=20 or not all(isinstance(v,str) and 0<len(v.strip())<=120 for v in options.values()):
                raise ValueError('需要 2 至 20 个选项，每项不超过 120 字')
            keys=list(options)
            values=[]
            for label in options.values():
                hyp='这段话的主题是'+label+'。' if re.search('[一-鿿]',label) else 'This text is about '+label+'.'
                scores=self.logits(text,hyp)
                values.append(scores[self.positive]-scores[self.negative])
            ps=probs(values)
            idx=ps.index(max(ps))
            return dict(answers={'intent':dict(choice=keys[idx],confidence=ps[idx])})
        if self.thresholds is not None:
            return multi_result(self.labels,self.logits(text),self.thresholds)
        scores=probs(self.logits(text))
        labels=[LABELS.get(k.lower(),k) for k in self.labels]
        idx=scores.index(max(scores))
        return dict(label=labels[idx],confidence=scores[idx],scores=dict(zip(labels,scores)))

# Johnson8187/Chinese-Emotion-Small @ a8b83db2: config.json only has LABEL_N.
# The author publishes the class order in the model card, not the config.
class ChineseEmotion(Classifier):
    labels=('平淡','关切','开心','愤怒','悲伤','疑问','惊奇','厌恶')
    task='fixed'
    def __init__(self,path,task):
        if task!='fixed' or path.name!='model.safetensors':raise ValueError('无效的中文情绪模型')
        os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
                          HF_HOME=str(Path(__file__).parent/'hf-cache'),TOKENIZERS_PARALLELISM='false')
        import torch
        from transformers import DebertaV2ForSequenceClassification,DebertaV2TokenizerFast
        torch.set_num_threads(max(1,min(4,(os.cpu_count() or 2)//2)))
        self.torch=torch
        self.tok=DebertaV2TokenizerFast.from_pretrained(str(path.parent),local_files_only=True)
        self.model=DebertaV2ForSequenceClassification.from_pretrained(
            str(path.parent),local_files_only=True,use_safetensors=True).eval()
        if self.model.config.num_labels!=len(self.labels):raise ValueError('中文情绪模型必须包含 8 个标签')
    def logits(self,text,hyp=None):
        inputs=self.tok(text,return_tensors='pt',truncation=True,max_length=512)
        with self.torch.inference_mode():
            return self.model(**inputs).logits[0].tolist()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--task',choices=('choice','fixed'),required=True)
    parser.add_argument('--port',type=int,required=True)
    parser.add_argument('--alias',required=True)
    parser.add_argument('--host',choices=(HOST,),required=True)
    args=parser.parse_args()
    cls=ChineseEmotion if args.model.suffix=='.safetensors' else Classifier
    classifier=cls(args.model,args.task)
    lock=threading.Lock()
    route='/v1/systemone' if args.task=='choice' else '/v1/classify'
    class Request(BaseHTTPRequestHandler):
        def reply(self,data,status=200):
            b=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        def do_GET(self):
            if self.path=='/health':return self.reply({'status':'ok','loaded':True})
            if self.path=='/v1/models':return self.reply({'data':[{'id':args.alias,'object':'model'}]})
            self.reply({},404)
        def do_POST(self):
            if self.path!=route:return self.reply({},404)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=262144:raise ValueError('请求大小不正确')
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict):raise ValueError('无效请求')
                with lock:result=classifier.predict(data)
            except (ValueError,TypeError,KeyError):return self.reply({'error':'请检查输入文本及分类选项'},400)
            except Exception:return self.reply({'error':'模型推理失败'},500)
            self.reply(result)
    ThreadingHTTPServer((args.host,args.port),Request).serve_forever()
if __name__=='__main__':main()
