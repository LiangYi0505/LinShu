"""Bounded local GGUF discovery. No writes, network access or model launches."""
from pathlib import Path
import os
import downloads
import recognize as r


def single(recipe):
    files=recipe.get('files',())
    if len(files)==1 and files[0].get('sha256') and files[0]['name'].lower().endswith('.gguf'):
        return files[0]


def candidates(root,entries,sizes,token):
    root=Path(root)
    seen=set()
    def match(p):
        if p in seen or p.suffix.lower()!='.gguf' or p.name.startswith('.'):return
        seen.add(p)
        try:
            if not p.is_absolute() or p.drive.startswith(chr(92)) or r.linked(p):return
            st=p.stat()
            if st.st_size in sizes and st.st_nlink==1 and p.is_file() and p.resolve(strict=True)==p:
                return st.st_size
        except (OSError,RuntimeError):pass
    for key,item in list(entries.items())[:2048]:
        r.check(token)
        if item.get('engine')!='gguf' or not item.get('path'):continue
        p=Path(item['path'])
        size=match(p)
        if size:yield size,p,key
    if not root.is_absolute() or not root.name or root.drive.startswith(chr(92)):return
    folders=[root]
    budget=2048
    for folder in folders:
        try:
            if r.linked(folder) or folder.resolve(strict=True)!=folder:continue
            with os.scandir(folder) as children:
                for f in children:
                    r.check(token)
                    budget-=1
                    if budget<0:return
                    if f.name.startswith('.'):continue
                    if folder==root and len(folders)<128 and f.is_dir(follow_symlinks=False):
                        folders.append(Path(f.path))
                    p=Path(f.path)
                    size=match(p)
                    if size:yield size,p,None
        except InterruptedError:raise
        except (OSError,RuntimeError):continue


def find(root,entries,recipes,token,report):
    wanted={v['repo']:single(v) for v in recipes if single(v)}
    if not wanted:return {}
    paths=list(candidates(root,entries,{item['size'] for item in wanted.values()},token))
    found={}
    for repo,item in wanted.items():
        name=Path(item.get('local',item['name'])).name.casefold()
        exact=None
        for size,path,key in sorted(paths,key=lambda row:(row[2] is None,row[1].name.casefold()!=name)):
            if size!=item['size']:continue
            r.check(token)
            try:
                downloads.pinned(path,item,token,tick=lambda n:report('核对本机文件 · '+path.name,n,size))
            except InterruptedError:raise
            except ValueError:
                if path.name.casefold()==name:exact=path
                continue
            except OSError as exc:
                raise ValueError('无法读取本机模型，请检查文件权限：'+str(path)) from exc
            found[repo]=(path,key)
            break
        else:
            if exact:raise ValueError('同名文件内容不同，已保留原文件。请核对版本或从模型库导入：'+str(exact))
    return found


def preflight(page,recipes,then):
    recipes=[v for v in recipes if single(v)]
    if not recipes:return then({})
    root=page.lib.store
    entries=dict(page.lib.entries)
    screen=page.screen
    def done(found):
        def resume():
            if (page.alive and page.app.content_page is page and not page.busy and not page.quit_pending
                    and not page.cancel.is_set() and screen==page.screen and root==page.lib.store
                    and not page.app.manager.busy):
                then(found)
        page.after_idle(resume)
    page.run('检查已有模型',lambda t,p:find(root,entries,recipes,t,p),done)


def pending(rows,transfers):
    refs={j['ref'] for j in transfers.snapshots() if j['state']!='已完成'}
    return next((t['title']+'已有下载记录，请先到下载中心查看。' for t in rows
                 if t['new'] and downloads.identity(t['recipe']) in refs),'')


def apply(rows,found,entries,app=None):
    for row in rows:
        repo=row['recipe']['repo']
        if not row['new'] or repo not in found:continue
        path,key=found[repo]
        if key:
            record=entries.get(key,{})
            if record.get('kind')!=row['kind'] or Path(record.get('path',''))!=path:
                raise ValueError('相同文件已收录，请到模型库检查用途：'+str(path))
            row.update(key=key,new=False,name=record.get('name') or row['name'])
            if app:
                spec=app.specs.get(key)
                rt=app.runtimes.get(key)
                if rt and rt.adopted:raise ValueError('相同文件由外部服务使用，请先在模型库核对。')
                if (spec and key not in app._path_issues and spec.command and spec.port
                        and record.get('enabled') and record.get('passed') and spec.final_category()==row['kind']):
                    row.update(valid=True,spec=spec)
                elif rt and app.manager.active(rt):
                    raise ValueError('请先停止待检测的模型：'+row['name'])
        else:
            row.update(local=path,new=False)


def describe(library,specs,issues):
    """Read-only on demand. Return plain strings, never UI objects."""
    import components
    from drawing.assets import Storage
    from toolbox import engine,plugins
    from starter import plan
    root=library.file.parent
    rows=plan(library,specs,issues=issues)
    def state(t):
        if t['valid']:return '已配置'
        return '待检测' if t['key'] else '未登记'
    registered=sum(it.get('engine')!='external' for it in library.entries.values())
    models=f'本机模型已收录 {registered} 个  ·  向量{state(rows[0])}  ·  重排{state(rows[1])}'
    try:
        base=(root.parent if (root.parent/'LinShu.install').is_file() else root)/'Components'
        seen=components.discover(root,base,specs)
        installed=components.find(specs)
        known=len(installed)
        bridge=f'SnowLuma  ·  已登记 {known} 份，另找到 {len(seen)} 份' if seen or known else '未找到 SnowLuma，可手动选择文件夹'
        versions=[v for _,v in installed.values() if v]+list(seen.values())
        if len(versions)>len(set(versions)):bridge+=' · 有同版本，先核对目录'
    except (OSError,ValueError,RuntimeError):
        bridge='未能检查 SnowLuma，请在消息桥接中选择目录'
    try:
        storage=Storage.from_library(library)
        saved=plugins.Profiles(plugins.Catalog(storage.home/'modules.json')).records()
        roots=engine.candidates(None,storage)
        for row in saved.values():
            if not row.get('root'):continue
            try:roots.setdefault(engine.locate(row['root']),None)
            except (OSError,ValueError,RuntimeError):pass
        aki=sum(engine.edition(p)=='绘世整合包' for p in roots)
        art=f'找到 {len(roots)} 份 ComfyUI（含绘世 {aki} 份）' if roots else '未找到 ComfyUI，可选目录或用内置引导安装'
    except (OSError,ValueError,RuntimeError):
        art='未能检查 ComfyUI，请在绘画中选择目录'
    return models,bridge,art
