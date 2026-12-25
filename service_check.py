"""Local, keyless discovery. A probe never launches or installs software."""
import http.client
import os
from dataclasses import dataclass
from pathlib import Path
import subprocess
from urllib.parse import urlsplit
import engines

DOWNLOAD='https://ollama.com/download/windows'
DEFAULT=11434

@dataclass(frozen=True)
class Result:
    state:str
    title:str
    hint:str
    action:str=''
    names:tuple=()

def candidates(explicit):
    if explicit:yield Path(explicit)
    for var,sub in (('LOCALAPPDATA','Programs/Ollama'),('ProgramFiles','Ollama'),('ProgramW6432','Ollama')):
        if os.getenv(var):yield Path(os.environ[var])/sub/'ollama.exe'
    paths=[os.getenv('PATH','')]
    if os.name=='nt':
        import winreg
        # Include updates made by an installer after Linshu started.
        for base,key in [(winreg.HKEY_CURRENT_USER,'Environment'),(winreg.HKEY_LOCAL_MACHINE,
                r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment')]:
            try:
                with winreg.OpenKey(base,key) as handle:
                    paths.append(winreg.QueryValueEx(handle,'Path')[0])
            except OSError:pass
    for path in paths:
        for folder in path.split(os.pathsep):
            if folder:yield Path(os.path.expandvars(folder.strip('"')))/'ollama.exe'

def find_ollama(explicit=''):
    for f in candidates(explicit):
        if not f.is_absolute() or f.name.lower()!='ollama.exe' or f.drive.startswith('\\\\'):continue
        try:
            if f.is_file():return f.resolve(strict=True)
        except (OSError,RuntimeError):continue

def running():
    try:
        import psutil
        return any((p.info['name'] or '').lower() in ('ollama','ollama.exe')
                   for p in psutil.process_iter(['name']))
    except Exception:return False

def refused(port,proto,explicit):
    if proto=='Ollama':
        host=os.getenv('OLLAMA_HOST','').strip()
        if host:
            try:
                endpoint=urlsplit(host if '://' in host else '//'+host)
                configured=endpoint.port or DEFAULT
                if configured!=port:
                    return Result('port','端口与 Ollama 配置不一致',
                        f'当前检测 {port}，OLLAMA_HOST 指定了 {configured}。请核对本机端口。','edit')
                if endpoint.hostname not in (engines.HOST,'localhost','0.0.0.0'):
                    return Result('port','未连接到本机 Ollama','请检查 Ollama 是否监听本机 IPv4 回环地址。','edit')
            except ValueError:
                return Result('port','Ollama 地址配置异常','请先核对 OLLAMA_HOST 的地址和端口。','edit')
        if running():
            return Result('port','Ollama 正在运行，但端口未响应',
                f'请稍后重试，或核对 Ollama 是否在本机 {port} 端口提供服务。','edit')
        if port==DEFAULT:
            if find_ollama(explicit):
                return Result('stopped','Ollama 服务尚未启动',
                    '一键启动仅在本机运行 Ollama，退出林枢后服务仍会运行。','start')
            return Result('missing','未检测到 Ollama 运行环境',
                '前往官网下载 Windows 版，安装后回到这里重新检测。','download')
    return Result('port',f'本机 {port} 端口未发现服务','请启动对应服务，或将端口改为服务实际使用的端口。','edit')

def check(port,proto,explicit='',timeout=4):
    try:
        names=engines.external(port,proto,allow_empty=True,timeout=timeout)
    except ConnectionRefusedError:
        return refused(port,proto,explicit)
    except TimeoutError:
        return Result('timeout','服务响应超时','服务可能正在加载模型，请稍后重新检测。','retry')
    except engines.HTTPStatusError as exc:
        if exc.status in (401,403):
            return Result('auth','服务需要授权','当前仅支持无需密钥的本机接口，请确认所选服务。','edit')
        if exc.status not in (404,405):
            return Result('http',f'服务返回 HTTP {exc.status}','请检查服务运行状态，稍后重新检测。','retry')
    except (ValueError,http.client.HTTPException):
        pass
    except OSError:
        return Result('error','无法读取本机服务','请检查本机服务状态及监听端口。','edit')
    else:
        if not names:
            return Result('empty','已连接，暂无可用模型','先在原服务中下载或加载模型，再回到这里重新检测。','retry')
        return Result('ok',f'已连接，发现 {len(names)} 个模型',
            '核对下方模型用途后逐个导入。只登记接口，不会复制权重。',names=tuple(names))
    return Result('protocol','返回内容与所选协议不符','请切换接口协议，或确认此端口提供的是模型列表接口。','edit')

def start(port,proto,explicit,cancel,report):
    # The service may already have started between detection and the user's click.
    before=check(port,proto,explicit)
    if before.state!='stopped' or cancel.is_set():return before
    exe=find_ollama(explicit)
    if not exe:return Result('missing','未找到 Ollama 程序','请检查安装位置或从官网下载后重试。','download')
    env=dict(os.environ,OLLAMA_HOST=f'{engines.HOST}:{port}')
    report('正在启动 Ollama，等待接口就绪')
    try:
        child=subprocess.Popen([str(exe),'serve'],cwd=str(exe.parent),env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except OSError:
        return Result('failed','Ollama 启动失败','请检查安装文件和运行权限，或手动运行 Ollama 后重新检测。','retry')
    for _ in range(24):
        if cancel.wait(.3):break
        result=check(port,proto,explicit,timeout=.45)
        if result.state not in ('port','timeout','stopped','error','missing'):return result
        if child.poll() is not None:
            return Result('failed','Ollama 启动后退出','请检查端口是否被占用，或手动打开 Ollama 查看提示。','retry')
    return Result('waiting','暂未确认 Ollama 就绪','已发出启动请求，请稍后重新检测。','retry')
