"""Pinned Windows releases. Nothing here installs, executes or updates a running bridge."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
import urllib.request

import recognize as r
from updates import Redirect

REPO='JosephTian876/SnowLuma'
RELEASES='https://github.com/'+REPO+'/releases'
API='https://api.github.com/repos/'+REPO+'/releases/latest'
PACKAGES={
    '2.4.4':(43367019,'ba901babe34d149f8f4292f7c3d69a7dbc7c9db77ee8ae1afb56f7dc141791f6'),
    '2.4.3':(43364089,'af8c74eabaed7b520a5d65c4d03e76572dcb4fb042d7ad744bd45e397d65f195'),
}
DEFAULT=next(iter(PACKAGES))


def filename(version):
    if version not in PACKAGES:raise ValueError('此版本还未收录，先更新林枢再试。')
    return 'SnowLuma-v'+version+'-win-x64.zip'


def url(version):
    return RELEASES+'/download/v'+version+'/'+filename(version)


def request(address,timeout=30,span=None):
    req=urllib.request.Request(address,headers={'User-Agent':'LinShu-SnowLuma','Accept-Encoding':'identity'})
    if span:req.add_header("Range",f"bytes={span[0]}-{span[1]}")
    return urllib.request.build_opener(Redirect()).open(req,timeout=timeout)


def latest(token,report):
    """Advisory only: a tag or remote digest never expands the local allowlist."""
    r.check(token)
    report('正在向 GitHub 查询 SnowLuma 正式版…')
    try:
        with request(API,15) as response:
            data=response.read(1024*1024+1)
        if len(data)>1024*1024:raise ValueError()
        release=json.loads(data)
        tag=release.get('tag_name')
        if release.get('prerelease') is not False or release.get('draft') is not False or not isinstance(tag,str) or not re.fullmatch(r'v\d{1,4}\.\d{1,4}\.\d{1,4}',tag):
            raise ValueError()
        version=tag[1:]
        if version in PACKAGES:
            size,sha=PACKAGES[version]
            if not any(a.get('name')==filename(version) and a.get('size')==size and a.get('digest')=='sha256:'+sha
                       and a.get('browser_download_url')==url(version) for a in release['assets']):
                raise ValueError()
    except (ValueError,AttributeError,TypeError,KeyError,RecursionError):
        raise ValueError('GitHub 发布信息与预期不符，请查看作者仓库。') from None
    except (http.client.HTTPException,OSError):
        raise ValueError('暂时连不上 GitHub，请稍后再试或打开作者仓库。') from None
    r.check(token)
    return version


def cached(path,version,token,report):
    size,digest=PACKAGES[version]
    if r.linked(path) or not path.is_file():return False
    st=path.stat()
    if st.st_size!=size or st.st_nlink!=1:return False
    h=hashlib.sha256()
    with path.open('rb') as src:
        while buf:=src.read(512*1024):
            r.check(token)
            if src.tell()>size:return False
            h.update(buf)
            report('核对接收目录里的 '+version,src.tell(),size)
    return h.hexdigest()==digest


BLOCK=1024*1024


def transfer(out,version,token,report):
    """A bounded window of ranges. Keep the original link for retries, never log signed redirects."""
    size,digest=PACKAGES[version]
    link=url(version)
    final=link
    sha=hashlib.sha256()
    count=0

    def write(data):
        nonlocal count
        r.check(token)
        count+=len(data)
        if count>size:raise ValueError('下载大小异常，已停止。')
        sha.update(data)
        out.write(data)
        report('GitHub · SnowLuma '+version,count,size)

    def part(start):
        nonlocal final
        end=min(start+BLOCK,size)-1
        for attempt in range(3):
            r.check(token)
            try:
                with request(link if attempt else final,span=(start,end)) as stream:
                    if start==0 and stream.status==200:
                        if stream.headers.get('Content-Length') not in (None,str(size)):
                            raise ValueError('没有收到匹配的 Windows x64 完整包。')
                        while True:
                            r.check(token)
                            data=stream.read(256*1024)
                            if not data:break
                            write(data)
                        return None
                    if stream.status!=206 or stream.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}':
                        raise ValueError('GitHub 分段信息异常，请稍后重试。')
                    chunks=[]
                    remaining=end-start+2
                    while remaining:
                        r.check(token)
                        buf=stream.read(min(65536,remaining))
                        if not buf:break
                        chunks.append(buf)
                        remaining-=len(buf)
                    payload=b''.join(chunks)
                    if len(payload)!=end-start+1:raise http.client.IncompleteRead(payload)
                    if start==0:final=stream.geturl()
                    return payload
            except InterruptedError:raise
            except (OSError,http.client.HTTPException):
                r.check(token)
                if (not start and count) or attempt==2:
                    raise ValueError('下载中断。请检查网络和磁盘空间，或从作者仓库下载 win-x64.zip 后选择 ZIP。') from None
                if token.wait(.5*(attempt+1)):r.check(token)

    first=part(0)
    if first is not None:
        write(first)
        # At most four 1 MiB replies in flight, written in order.
        starts=iter(range(BLOCK,size,BLOCK))
        with ThreadPoolExecutor(max_workers=4,thread_name_prefix='snow-segment') as pool:
            pending=deque(pool.submit(part,i) for i in islice(starts,4))
            while pending:
                write(pending.popleft().result())
                i=next(starts,None)
                if i is not None:pending.append(pool.submit(part,i))
    if count!=size or sha.hexdigest()!=digest:
        raise ValueError('完整包 SHA-256 不匹配，已丢弃本次下载。')



def fetch(folder,version,token,report):
    """Reuse an exact ZIP. Publish the temporary file only after the entire SHA-256 matches."""
    r.check(token)
    path=Path(folder)/filename(version)
    size,_=PACKAGES[version]
    if path.exists() or path.is_symlink():
        if cached(path,version,token,report):return path
        raise ValueError('接收目录里已有同名文件，但校验不一致。请先移走该文件再下载，原文件未改动。')
    if shutil.disk_usage(folder).free<size+64*r.SIZE:raise ValueError('接收目录空间不足，请先腾出至少 110 MB。')
    tmp=None
    try:
        report('连接 GitHub · SnowLuma '+version,0,size)
        with tempfile.NamedTemporaryFile(dir=folder,prefix='snow-',suffix='.part',delete=False) as out:
            tmp=Path(out.name)
            transfer(out,version,token,report)
            out.flush()
            os.fsync(out.fileno())
        r.check(token)
        # Windows rename fails if another instance created the destination.
        if path.exists() or path.is_symlink():raise ValueError('接收目录文件已变化，请重新检查。')
        tmp.rename(path)
        return path
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)

