"""Produce the shareable build from an explicit allowlist, never from a user data tree."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from importlib import metadata
import sys,json,hashlib,tempfile,os,subprocess,io,urllib.request
from app_version import VERSION

HERE=Path(__file__).resolve().parent
DND='vendor/tkinterdnd2/tkdnd/win-x64/'
DND_LICENSE='vendor/tkinterdnd2-0.4.3.dist-info/LICENSE'
FILES="""drawing/resources.py drawing/resource_index.json drawing/resource_view.py drawing/anime.py drawing/anime_layout.py test_resources.py browser_links.py test_browser_links.py drawing/atelier.py drawing/shelf.py drawing/studio.zip test_atelier.py drawing/routes.py test_art_routes.py test_market.py test_comfy_profiles.py test_download_routes.py
drawing/connector.py toolbox/__init__.py toolbox/bridge.py toolbox/engine.py toolbox/flows.py toolbox/plugins.py toolbox/protocol.py toolbox/portable.py toolbox/panel.py toolbox/view.py
toolbox/bundle/main.py toolbox/bundle/metadata.yaml toolbox/bundle/_conf_schema.json test_modules.py
market_index.py market_controls.py drawing/__init__.py drawing/catalog.py drawing/catalog.json drawing/cabin.jpg drawing/graphs.py drawing/assets.py drawing/service.py drawing/comfy.py drawing/panel.py drawing/view.py test_drawing.py component_sources.py component_panel.py components.py test_components.py quick_start.py snowluma_files.json retrieval.py retrieval_panel.py lab_panel.py lab_work.py test_lab.py model_feed.py feed_panel.py sign_feed.py model-index.json housekeeping.py care_panel.py downloads.py tools_panel.py test_manager.py load_control.py scenes.py agent_service.py test_beta.py gateway.py agent_panel.py astrbot_link.py test_agent.py environment_doctor.py app_version.py updates.py ui_lifetime.py starter.py installer.nsi test_delivery.py test_stress.py
.github/workflows/release.yml .gitignore .gitattributes README.md linshu.png console.png LICENSE CONTRIBUTING.md simple_ui.py model_search.py test_simple.py service_check.py test_service_check.py log_views.py test_log_views.py machine_fit.py test_machine_fit.py download_nodes.py test_nodes.py test_nodes_ui.py help_center.py guide_content.py test_help.py ai_model_center.py ink.py links.py managed.py ridge.png linshu.ico catalog_loader.py gpu_probe.py
build.ps1 test_actions.py test_config.py test_categories.py test_links.py test_plan.py runners/base.py
runners/http_bridge.py runners/local_process.py runners/openai_compat.py runners/__init__.py ridge.py
requirements.txt window_style.py test_windows.py frame_capture.py themes.py test_appearance.py
motion.py test_motion.py recognize.py engines.py inventory.py voice_host.py judge_host.py test_judge.py hub_ui.py check_library.py
recipes.json engine.json 快速开始.txt test_inventory.py test_studio.py release.py studio.py accel.py playground.py dispatch.py scheduling_ui.py test_dispatch.py vulkan.json vendor/tkinterdnd2/__init__.py
vendor/tkinterdnd2/TkinterDnD.py""".split()+[DND_LICENSE]
def digest(data):return hashlib.sha256(data).hexdigest()
def notices():
    yield 'LinShu/LICENSE',(HERE/'LICENSE').read_bytes()
    yield 'vulkan/LICENSE-LLVM-OpenMP',(HERE/'vulkan/LICENSE-LLVM-OpenMP').read_bytes()
    for f in (HERE/'engine').glob('*LICENSE'):
        yield 'llama.cpp/'+f.name,f.read_bytes()
    yield 'tkinterdnd2/LICENSE',(HERE/DND_LICENSE).read_bytes()
    yield 'tkdnd/LICENSE.txt',(HERE/DND/'tkdnd.tcl').read_bytes().split(b'package require Tk')[0]
    yield 'Python/LICENSE.txt',(Path(sys.base_prefix)/'LICENSE.txt').read_bytes()
    yield 'Tk/license.terms',(Path(sys.base_prefix)/'tcl/tk8.6/license.terms').read_bytes()
    for name in ('customtkinter','darkdetect','Pillow','pystray','PyYAML','psutil','packaging','six','pyinstaller','cryptography','cffi','pycparser'):
        d=metadata.distribution(name)
        for f in d.files:
            if '.dist-info/' in str(f) and f.name.upper().startswith(('LICENSE','COPYING')):
                yield f'{name}-{d.version}/{f.name}',Path(f.locate()).read_bytes()

def write(out,items,public_hash=None):
    with tempfile.NamedTemporaryFile(dir=out.parent,delete=False) as fp:tmp=Path(fp.name)
    try:
        with ZipFile(tmp,'w',compression=ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in items.items():z.writestr(k,v)
        with ZipFile(tmp) as z:
            assert not z.testzip() and set(z.namelist())==set(items)
            if public_hash:
                assert digest(z.read('林枢/林枢.exe'))==public_hash
                assert all(k in ('林枢/林枢.exe','林枢/public.edition','林枢/快速开始.txt') or k.startswith('林枢/licenses/') for k in z.namelist())
            else:
                for k in z.namelist():
                    if k.endswith('.py'):compile(z.read(k),k,'exec')
        tmp.replace(out)
        print(out.name,len(items),out.stat().st_size,digest(out.read_bytes()))
    finally:tmp.unlink(missing_ok=True)

def build(dest):
    dest=Path(dest).resolve()
    dest.mkdir(parents=True,exist_ok=True)
    engines=json.loads((HERE/'engine.json').read_text('utf8'))
    assert set(engines)=={f.name for f in (HERE/'engine').iterdir()}
    for f,h in engines.items():assert digest((HERE/'engine'/f).read_bytes())==h
    vk=json.loads((HERE/'vulkan.json').read_bytes())
    for f,h in vk.items():assert digest((HERE/'vulkan'/f).read_bytes())==h
    exe=(HERE/'dist/林枢·松间.exe').read_bytes()
    print('EXE',len(exe),digest(exe))
    guide=(HERE/'快速开始.txt').read_text('utf-8-sig').replace('\n','\r\n').encode('utf-8-sig')
    pub={'林枢/林枢.exe':exe,'林枢/public.edition':('LinShu Public '+VERSION+'\r\n').encode(),'林枢/快速开始.txt':guide}
    pub.update({'林枢/licenses/'+name:body for name,body in notices()})
    write(dest/('LinShu-Portable-'+VERSION+'-x64.zip'),pub,digest(exe))
    src={k:(HERE/k).read_bytes() for k in FILES}
    src.update({'engine/'+f:(HERE/'engine'/f).read_bytes() for f in engines})
    src.update({'vulkan/'+f:(HERE/'vulkan'/f).read_bytes() for f in vk})
    src.update({DND+f.name:f.read_bytes() for f in (HERE/DND).iterdir() if f.suffix in ('.tcl','.dll','.lib')})
    write(dest/('LinShu-Source-'+VERSION+'.zip'),src)

NSIS_SHA='ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8'
def compiler():
    import zipfile
    temp=HERE/'temp'
    temp.mkdir(exist_ok=True)
    path=temp/'nsis-3.13.zip'
    if not path.exists() or digest(path.read_bytes())!=NSIS_SHA:
        for mirror in ('downloads.sourceforge.net','cfhcable.dl.sourceforge.net','deac-riga.dl.sourceforge.net'):
            try:
                with urllib.request.urlopen('https://'+mirror+'/project/nsis/NSIS%203/3.13/nsis-3.13.zip',timeout=32) as r:
                    blob=r.read(6000000)
                if digest(blob)!=NSIS_SHA:continue
                tmp=path.with_suffix('.part')
                tmp.write_bytes(blob)
                tmp.replace(path)
                break
            except OSError:continue
        else:raise ValueError('未取得校验匹配的 NSIS 编译器')
    blob=path.read_bytes()
    if digest(blob)!=NSIS_SHA:raise ValueError('NSIS 文件不匹配')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:z.extractall(temp/'toolchain')
    return temp/'toolchain/nsis-3.13/Bin/makensis.exe'

def installer():
    from PIL import Image
    dst=HERE/'dist'
    notice=b'\xef\xbb\xbf'+b''.join(b'\r\n\r\n=== '+n.encode()+b' ===\r\n'+b for n,b in notices())
    (dst/'ThirdPartyNotices.txt').write_bytes(notice)
    Image.open(HERE/'linshu.ico').convert('RGBA').save(dst/'icon.png')
    nsis=compiler()
    base,_,beta=VERSION.partition('-beta.')
    numeric=base+'.'+(beta or '65535')
    subprocess.run([str(nsis),'/V2','/DVERSION='+VERSION,'/DNUMERIC='+numeric,'installer.nsi'],cwd=HERE,check=True)
    paths=[dst/('LinShu-'+k+'-'+VERSION+'-x64.'+ext) for k,ext in [('Setup','exe'),('Portable','zip')]]
    paths.append(dst/('LinShu-Source-'+VERSION+'.zip'))
    hashes=''.join(digest(p.read_bytes())+'  '+p.name+'\n' for p in paths)
    (dst/'SHA256SUMS.txt').write_text(hashes,encoding='ascii')
    print(hashes)

if __name__=='__main__':
    build(HERE/'dist')
    installer()
