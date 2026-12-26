"""Only GitHub releases in the current update channel. No automatic download or execution on startup."""
from pathlib import Path
import hashlib,json,os,queue,re,subprocess,sys,tempfile,threading
import urllib.error,urllib.request
from urllib.parse import urlsplit
from tkinter import messagebox,simpledialog
from app_version import REPO,VERSION
from themes import palette as P

LIMIT=250*1024**2
def version(tag):
    v=re.fullmatch(r'v?((?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4}))',tag)
    if not v:raise ValueError('只接受 v主版本.次版本.修订号 的正式发布。')
    return tuple(map(int,v[1].split('.')))

def repo_id(value):
    s=value.strip().rstrip('/').removeprefix('https://github.com/').removesuffix('.git')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}',s):
        raise ValueError('请输入 GitHub 的 用户名/仓库名 或完整仓库网址。')
    return s

def rank(tag):
    """Sort a stable version after every beta of the same version."""
    if not isinstance(tag,str):raise ValueError('版本号无效')
    base,sep,number=tag.partition('-beta.')
    if sep and not re.fullmatch('[1-9][0-9]{0,3}',number):raise ValueError('Beta 序号无效')
    return (*version(base),int(number) if sep else 65535)

BETA='-beta.' in VERSION
CHANNEL='Beta' if BETA else '正式版'
def release_order(tag):
    # Keep rank() identical to the on-disk installer marker.
    key = rank(tag)
    if key[:3] == (1, 11, 0) and 1 <= key[-1] <= 54:
        return (0, 0, 0, key[-1])
    return key

def select_release(repo,rows,current=VERSION):
    repo=repo_id(repo)
    if not isinstance(rows,list):raise ValueError('GitHub 返回的版本数据无效')
    best=None
    best_rank=release_order(current)
    eligible=0
    for row in rows:
        if not isinstance(row,dict) or row.get('draft'):continue
        tag=row.get('tag_name')
        if not isinstance(tag,str) or not tag.startswith('v'):continue
        try:key=release_order(tag)
        except ValueError:continue
        preview=bool(row.get('prerelease')) or '-beta.' in tag
        if preview and '-beta.' not in current:continue
        if preview and key[-1]==65535:key=(*key[:3],0)
        eligible+=1
        if key>best_rank:best,best_rank=row,key
    if not eligible:raise ValueError('已连接 '+repo+'，暂无可用版本。')
    if best is None:return None
    return asset_info(repo,best)

def stable(repo,body):
    if not isinstance(body,dict) or body.get('draft') or body.get('prerelease') or '-beta.' in body.get('tag_name',''):
        raise ValueError('暂无正式版')
    return select_release(repo,[body],VERSION.split('-')[0])

def asset_info(repo,body):
    tag=body['tag_name']
    name='LinShu-Setup-'+tag[1:]+'-x64.exe'
    url='https://github.com/'+repo+'/releases/download/'+tag+'/'+name
    item=next((i for i in body.get('assets',[]) if i.get('name')==name),None)
    if not item or item.get('browser_download_url','').lower()!=url.lower():raise ValueError('该版本缺少对应的 x64 安装包。')
    digest=item.get('digest') or ''
    if not re.fullmatch('sha256:[0-9a-f]{64}',digest):raise ValueError('发布缺少 GitHub SHA-256，已停止下载。')
    size=item.get('size')
    if type(size)!=int or not 0<size<=LIMIT:raise ValueError('安装包大小异常。')
    return dict(tag=tag,url=item['browser_download_url'],name=name,size=size,sha=digest[7:],notes=str(body.get('body') or '')[:700])

class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlsplit(newurl)
        if u.scheme!='https' or u.netloc.lower() not in ('github.com','api.github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'):
            raise ValueError('下载地址不是 GitHub 官方域名。')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def open_url(url):
    req=urllib.request.Request(url,headers={'User-Agent':'LinShu-Update/'+VERSION,'Accept-Encoding':'identity'})
    return urllib.request.build_opener(Redirect()).open(req,timeout=30)

def check(repo,current=VERSION):
    repo=repo_id(repo)
    path='https://api.github.com/repos/'+repo+'/releases'
    if '-beta.' not in current:
        with open_url(path+'/latest') as f:
            raw=f.read(2*1024**2+1)
        if len(raw)>2*1024**2:raise ValueError('发布数据过大')
        return stable(repo,json.loads(raw))
    with open_url(path+'?per_page=100') as f:
        raw=f.read(8*1024**2+1)
    if len(raw)>8*1024**2:raise ValueError('发布数据过大')
    return select_release(repo,json.loads(raw),current)

def fetch(info,folder,report,cancel):
    folder.mkdir(parents=True,exist_ok=True)
    sha=hashlib.sha256()
    n=0
    tmp=None
    try:
        with open_url(info['url']) as stream,tempfile.NamedTemporaryFile(dir=folder,delete=False,suffix='.part') as out:
            tmp=Path(out.name)
            while chunk:=stream.read(512*1024):
                if cancel.is_set():raise InterruptedError('已取消更新')
                n+=len(chunk)
                if n>info['size']:raise ValueError('安装包超过发布大小。')
                sha.update(chunk)
                out.write(chunk)
                report(int(n*100/info['size']))
            out.flush()
            os.fsync(out.fileno())
        if n!=info['size'] or sha.hexdigest()!=info['sha']:raise ValueError('完整性校验未通过，未安装。')
        if cancel.is_set():raise InterruptedError('已取消更新')
        with tmp.open('rb') as f:
            if f.read(2)!=b'MZ':raise ValueError('未收到 Windows 安装程序。')
        path=folder/info['name']
        tmp.replace(path)
        return path
    finally:
        if tmp:tmp.unlink(missing_ok=True)

class Updates:
    def __init__(self,page):
        self.page=page
        self.dir=page.app.library.file.parent
        self.pref=self.dir/'linshu_updates.json'
        self.repo=REPO
        if not REPO:
            try:self.repo=repo_id(json.loads(self.pref.read_bytes())['repo'])
            except (OSError,KeyError,ValueError,TypeError,AttributeError):pass
        self.status=''
        self.busy=False
        self.release=None
        self.installer=None
        self.cancel=threading.Event()
    def draw(self,c,x,y,w):
        end=x+w-20
        c.rect(x,y,w,110,15,P.PANEL,P.LINE)
        self.page.section(c,x+24,y+31,'软件更新','restart',P.ACCENT,P.TINT)
        c.label(x+164,y+31,'v'+VERSION,14,P.ACCENT,True)
        c.label(x+24,y+79,self.status or (('GitHub · '+self.repo) if self.repo else '尚未绑定发布仓库。绑定后可检查、下载并验证新版本。'),13,P.SUB,limit=w-195)
        if not REPO and self.repo and not self.busy:
            c.button(end-250,y+15,105,34,'update-source',self.bind,'link','更换仓库',col=P.SUB)
        title='取消' if self.busy else '安装更新' if self.installer else '下载更新' if self.release else '检查更新' if self.repo else '绑定 GitHub'
        c.button(end-132,y+13,132,38,'update-check',self.action,'close' if self.busy else 'download' if self.release else 'restart' if self.repo else 'link',title,
                 col=P.ACCENT,bg=P.TINT,hover=P.TINT_HOVER,bold=True)
        c.label(end,y+79,('发现 '+self.release['tag'] if self.release else CHANNEL+'  ·  Windows x64'),12,P.DIM,anchor='e')
        c.hit(x+20,y+55,w-200,46,'update-info',None,self.status or (('https://github.com/'+self.repo+'/releases  ·  ' if self.repo else '')+('检查 Beta 及正式版' if BETA else '只检查正式版')))
    def bind(self):
        if REPO or self.busy:return
        app=self.page.app
        s=simpledialog.askstring('绑定 GitHub 发布仓库','输入你信任的仓库网址或 用户名/仓库名。\n后续安装程序将从该仓库的 Releases 下载。',initialvalue=self.repo,parent=app)
        if s is None:return
        try:
            repo=repo_id(s)
            if not messagebox.askokcancel('确认更新来源','仅从此仓库接收后续更新？\nhttps://github.com/'+repo,parent=app):return
            self.dir.mkdir(exist_ok=True,parents=True)
            with tempfile.NamedTemporaryFile(dir=self.dir,delete=False) as f:
                tmp=Path(f.name);f.write(json.dumps(dict(repo=repo)).encode())
            try:tmp.replace(self.pref)
            finally:tmp.unlink(missing_ok=True)
            self.repo=repo
            self.status='已绑定 '+repo+'，点击检查更新。'
            self.release=self.installer=None
            self.page.canvas.schedule()
        except (OSError,ValueError) as ex:app.toast(str(ex),'error')
    def action(self):
        if self.busy:self.cancel.set();return
        if not self.repo:return self.bind()
        if self.installer:return self.install()
        app=self.page.app
        rel=self.release
        if rel and not messagebox.askokcancel('下载 '+rel['tag'],self.repo+'    /    %.1f MB'%(rel['size']/1048576)+'\n\n'+rel['notes']+'\n\n下载后先验证 SHA-256，不会自动安装。',parent=app):return
        self.busy=True
        self.cancel.clear()
        self.status='正在下载…' if rel else '正在检查 GitHub · '+CHANNEL+'…'
        self.page.canvas.schedule()
        q=queue.SimpleQueue()
        def work():
            try:
                value=fetch(rel,self.dir/'updates',lambda n:q.put(('progress',n)),self.cancel) if rel else check(self.repo)
                q.put(('done',value))
            except urllib.error.HTTPError as ex:
                ex.close()
                q.put(('error','找不到公开仓库或该通道尚未发布。' if ex.code==404 else 'GitHub 请求失败 · HTTP '+str(ex.code)))
            except Exception as ex:q.put(('error',str(ex)[:190]))
        def poll():
            if self.page._disposed:return
            while not q.empty():
                typ,v=q.get_nowait()
                if typ=='progress':self.status='下载中 · '+str(v)+'%'
                else:
                    self.busy=False
                    if self.cancel.is_set():self.status='已取消'
                    elif typ=='error':self.status=v
                    elif rel:
                        self.installer=v
                        self.status='已通过 GitHub SHA-256 校验，空闲时可安装。'
                    else:
                        self.release=v
                        self.status='当前已是最新版本 · '+CHANNEL if not v else self.repo+' · '+v['name']
            self.page.canvas.schedule()
            if self.busy:self.page.later(140,poll)
        threading.Thread(target=work,daemon=True,name='release-check').start()
        self.page.later(140,poll)
    def install(self):
        app=self.page.app
        root=Path(sys.executable).resolve().parent
        if not getattr(sys,'frozen',False) or not (root/'LinShu.install').exists():
            os.startfile(str(self.installer.parent));return
        if app.manager.busy or any(app.manager.active(rt) for rt in app.runtimes.values()):
            return app.toast('请先停止运行中的服务，更新不会自动中断模型。','error')
        if not messagebox.askokcancel('更新林枢','退出林枢并打开安装向导？\n来源：'+self.repo+'\n版本：'+self.release['tag']+'\n位置：'+str(root)+'\n保留 Data 中的配置、模型和运行环境。',parent=app):return
        try:
            if self.installer.is_symlink() or self.installer.stat().st_size!=self.release['size']:raise ValueError('安装文件已改变')
            with self.installer.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!=self.release['sha']:raise ValueError('安装文件已改变')
            # NSIS /D is the last unquoted argument, including paths with spaces.
            cmd=subprocess.list2cmdline([str(self.installer),'/UPDATE'])+' /D='+str(root)
            subprocess.Popen(cmd,executable=str(self.installer),cwd=str(self.installer.parent))
        except (ValueError,OSError) as ex:
            self.installer=None
            self.status=str(ex)
            self.page.canvas.schedule()
            return
        app._quit_app()
