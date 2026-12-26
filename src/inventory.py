"""The model inventory is separate from the original AstrBot manager_config."""
import os,shutil,json,uuid,threading,tempfile,sys,socket
from pathlib import Path
from contextlib import closing
import recognize as r
import engines as e
import links

def location():
    frozen=getattr(sys,'frozen',False)
    app=Path(sys.executable if frozen else __file__).resolve().parent
    legacy=Path('E:/model')
    data=app/'Data'
    # Public copies never adopt a configuration placed next to a downloaded executable.
    if not frozen and os.environ.get('LINSHU_TEST_ROOT'):return Path(os.environ['LINSHU_TEST_ROOT']).resolve(),False
    if frozen and (app/'LinShu.install').is_file():
        personal=(app==Path('E:/LinShu') and (app/'personal.edition').is_file()
                  and (data/'manager_config.json').is_file() and (data/'catalog').is_dir())
        return data,personal
    if (not frozen or app==legacy.resolve()) and (legacy/'manager_config.json').is_file() and (legacy/'catalog').is_dir() and not (app/'public.edition').exists():
        return legacy.resolve(),True
    return Path(os.getenv('LOCALAPPDATA',Path.home()))/'LinShu',False

def identifier():return 'ls_'+uuid.uuid4().hex[:12]

def allocate(used):
    for port in range(9000,11000):
        if port==9820 or port in used or port in links.PORTS.values():continue
        with closing(socket.socket()) as s:
            try:s.bind((e.HOST,port))
            except OSError:continue
        used.add(port)
        return port
    raise OSError('没有可用的本地端口')

def discard(folder):
    if folder and Path(folder).exists() and Path(folder).name.startswith('.linshu-import-') and not r.linked(Path(folder)):
        shutil.rmtree(folder,ignore_errors=True)

class Library:
    def __init__(self,root,legacy=False):
        root=Path(root).resolve()
        self.file=Path(root)/'linshu_library.json'
        self.raw=None
        self.store=Path(root)/'models'
        self.entries={}
        self.gateway_port=9820
        self.error=''
        self.engines=e.Engines(root,legacy)
        if self.file.exists():
            try:
                self.raw=self.file.read_bytes()
                obj=json.loads(self.raw)
                if obj['version']!=1:raise ValueError('模型库版本不支持')
                path=Path(obj['store'])
                if not path.is_absolute():raise ValueError('模型库路径无效')
                entries=obj['items']
                if not isinstance(entries,dict):raise ValueError('模型库索引无效')
                for k,v in entries.items():
                    if not k.startswith('ls_') or k!=v['id'] or v['kind'] not in r.KINDS or not isinstance(v['name'],str):
                        raise ValueError('模型记录无效')
                    if v.get('port') and not 1<=v['port']<=65535:raise ValueError('模型端口无效')
                    self.spec(v)
                self.store=path.resolve()
                self.entries=entries
            except Exception as ex:self.error='模型库读取失败，未覆盖原文件：'+str(ex)

    def commit(self,entries,folder=None):
        if self.error:raise ValueError(self.error)
        folder=folder or self.store
        self.file.parent.mkdir(exist_ok=True,parents=True)
        new=json.dumps(dict(version=1,store=str(folder),items=entries),indent=2,ensure_ascii=False).encode()
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=self.file.parent,delete=False) as f:
                tmp=Path(f.name)
                f.write(new)
                f.flush()
                os.fsync(f.fileno())
            if (self.file.read_bytes() if self.file.exists() else None)!=self.raw:
                raise ValueError('模型库已被其他程序修改，请重启林枢')
            os.replace(tmp,self.file)
            self.entries,self.store,self.raw=entries,folder,new
        finally:
            if tmp:tmp.unlink(missing_ok=True)

    def spec(self,it):
        run=r.mode(it)
        cmd=self.engines.command(it) if run and it.get('enabled') else []
        base=str(self.engines.home) if cmd else str(Path(it.get('path','')).parent)
        return dict(key=it['id'],name=it['name'],display_name=it.get('alias') or it.get('result') or it['why'],
                    command=cmd,cwd=base,port=it.get('port'),category=it['kind'],serves=it.get('path',''),
                    env={'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONNOUSERSITE':'1'})

    def change_dir(self,folder):
        folder=Path(folder).resolve()
        folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):pass
        self.commit(self.entries,folder)

    def remove(self,k):
        self.commit({i:v for i,v in self.entries.items() if i!=k})

    def connect(self,port,proto,name,kind):
        if any(v.get('port')==port and v['name']==name for v in self.entries.values()):raise ValueError('同一接口的模型已在库中')
        k=identifier()
        it=dict(id=k,name=name,kind=kind,engine='external',protocol=proto,port=port,enabled=False,why=proto+' · 仅连接，不管理进程',path='',fmt='API',size=0)
        self.commit({**self.entries,k:it})

    def preview(self,paths,specs,cancel,report,recipe=None,prepared=None):
        staging=None
        try:
            if self.error:raise ValueError(self.error)
            results=[]
            reasons=[]
            if recipe or any(str(p).lower().endswith('.zip') for p in paths):
                self.store.mkdir(parents=True,exist_ok=True)
                staging=Path(tempfile.mkdtemp(prefix='.linshu-import-',dir=self.store)).resolve()
            if recipe:
                dest=staging/recipe['repo'].split('/')[1]
                dest.mkdir()
                if prepared:prepared(dest,cancel,report)
                else:e.fetch(recipe,dest,cancel,report)
                paths=[dest]
            for i,path in enumerate(paths):
                r.check(cancel)
                src=Path(path).resolve(strict=True)
                if src.is_file() and src.suffix.lower()=='.zip':
                    d=staging/('pack'+str(i))
                    d.mkdir()
                    r.unpack(src,d,cancel,report)
                    src=d
                report('分析模型结构 · '+src.name,0,0)
                try:items=r.scan(src,cancel)
                except InterruptedError:raise
                except ValueError as exc:
                    reasons.append(src.name+'：'+str(exc))
                    continue
                if recipe:
                    import vision
                    if vision.pair(recipe):
                        items=vision.combine(items)
                if len(items)==1 and staging and src.name.startswith('pack') and staging in src.parents and items[0]['name'].startswith('pack'):
                    items[0]['name']=Path(path).stem
                    if items[0]['kind']==r.OTHER:
                        items[0]['kind']=r.hint(Path(path).stem)
                for item in items:
                    item['copy']=bool(staging and staging in src.parents)
                    if recipe:
                        if recipe.get('runtime')=='emotion':
                            if item['fmt']!='SAFETENSORS' or recipe['repo']!='Johnson8187/Chinese-Emotion-Small' or len(items)!=1:
                                raise ValueError('中文情绪模型与清单不符')
                            item.update(engine='judge',runtime='emotion',judge_mode='fixed',judge_lang='zh',
                                        judge_family=recipe['family'],why='中文八类情绪 · Safetensors · CPU')
                        elif recipe.get('judge_mode') and item['fmt']=='ONNX':
                            item.update(engine='judge',judge_mode=recipe['judge_mode'],judge_lang=recipe['judge_lang'],
                                        judge_family=recipe['family'],why='ONNX · '+recipe['family'])
                        if recipe.get('context'):item['catalog_ctx']=recipe['context']
                        item.update(kind=recipe['kind'],repo=recipe['repo'],revision=recipe.get('rev',''),name=recipe['name'],why='校验通过 · '+item['why'])
                    results.append(item)
            if not results:raise ValueError('；'.join(reasons) or '请选择模型文件')
            if len(results)>200:raise ValueError('请一次选择不超过 200 个候选模型')
            existing={v.get('stamp') for v in self.entries.values() if v.get('stamp')}
            known=set()
            for spec in specs.values():
                for path in links.options(spec.command,'--model','-m'):
                    known.add(os.path.normcase(os.path.abspath(os.path.join(spec.cwd,path))))
                    if spec.group=='tts':known.add(os.path.normcase(os.path.join(str(self.file.parent/'models'),path)))
            used={s.port for s in specs.values()}|{self.gateway_port}
            seen=set()
            for item in results:
                p=Path(item['path'])
                same=any(os.path.normcase(str(q)) in known for q in (p,p.parent))
                dup=same or item['stamp'] in existing or item['stamp'] in seen
                seen.add(item['stamp'])
                item.update(id=identifier(),duplicate=dup,selected=not dup,port=allocate(used) if r.mode(item) and not dup else None)
            return results,staging,reasons
        except Exception:
            if staging and staging.exists():discard(staging)
            raise

    def install(self,items,staging,trial,host,specs,cancel,report):
        """Commit each selected asset before testing so a failed test is recoverable."""
        out=[]
        used={s.port for s in specs.values()}|{self.gateway_port}
        for original in items:
            if not original.get('selected') or original.get('duplicate'):continue
            if cancel.is_set():break
            it=original.copy()
            k=it['id']
            created=None
            try:
                it.pop('selected',None)
                it.pop('duplicate',None)
                if it['copy']:
                    report('存放模型 · '+it['name'],0,0)
                    # Only move data out of an application-owned staging tree.
                    source=Path(it['path'])
                    source.relative_to(staging)
                    final=self.store/(source.parent.name[:42].rstrip(' .')+'-'+k)
                    if final.exists():raise FileExistsError(str(final))
                    files=list(map(Path,it['files']))
                    if it['fmt']=='GGUF':
                        final.mkdir()
                        created=final
                        for f in files:
                            f.relative_to(staging)
                            f.rename(final/f.name)
                    else:
                        # Copy supporting files while excluding other unselected weights.
                        final.mkdir()
                        created=final
                        for f in list(source.parent.rglob('*')):
                            r.check(cancel)
                            if not f.is_file():continue
                            rel=f.relative_to(source.parent)
                            if len(rel.parts)>1 and rel.parts[0] not in ('speech_tokenizer','1_Pooling','tokenizer','vocoder'):continue
                            if len(rel.parts)==1 and f not in files and f.suffix.lower() in r.WEIGHTS|{'.gguf'}:continue
                            dest=final/rel
                            dest.parent.mkdir(exist_ok=True,parents=True)
                            if f in files:f.rename(dest)
                            else:
                                try:os.link(f,dest)
                                except OSError:shutil.copy2(f,dest)
                    it['path']=str(final/source.name)
                    it['files']=[str(final/f.name) for f in files]
                it['copy']=False
                if not Path(it['path']).is_file():raise ValueError('找不到模型文件')
                mode=r.mode(it)
                if mode:
                    if not it.get('port') or (it['port'] in used and k not in specs):it['port']=allocate(used)
                    used.add(it['port'])
                else:it['port']=None
                it['enabled']=False
                it['passed']=False
                it['result']='待安装环境' if mode else '仅收录 · '+it['why']
                r.check(cancel)
                self.commit({**self.entries,k:it.copy()})
                created=None
                if mode:
                    if mode=='llama' or trial or self.engines.ready(mode):
                        self.engines.prepare(mode,cancel,report)
                        it['enabled']=True
                        it['result']='已配置 · 未测试'
                    if trial:
                        spec=host.ModelSpec(**self.spec(it))
                        error=links.validate(spec,specs)
                        if error:raise ValueError(error)
                        it['result']=e.trial(self.engines,it,cancel,report,host,spec)
                        it['passed']=True
                    self.commit({**self.entries,k:it.copy()})
                out.append((k,it['name'],it['result'],True))
            except Exception as ex:
                if created and created.parent==self.store and created.name.endswith(k):shutil.rmtree(created,ignore_errors=True)
                why=str(ex) or type(ex).__name__
                if k in self.entries:
                    it.update(result='待修复 · '+why[:240],passed=False,enabled=False)
                    try:self.commit({**self.entries,k:it.copy()})
                    except Exception as failure:why+='；'+str(failure)
                out.append((k,it['name'],why,False))
        return out

