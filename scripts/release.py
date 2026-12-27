"""Produce the shareable build from an explicit allowlist, never from a user data tree."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from importlib import metadata
import sys,json,hashlib,tempfile,os,subprocess,io,urllib.request
HERE = Path(__file__).resolve().parents[1]
SRC = HERE / 'src'
sys.path.insert(0, str(SRC))
from app_version import VERSION

DND_LICENSE = 'src/vendor/tkinterdnd2-0.4.3.dist-info/LICENSE'
DND = 'src/vendor/tkinterdnd2/tkdnd/win-x64/'
# Release only explicitly reviewed paths, even if the working tree contains private data.
FILES = (HERE/'scripts/source-files.txt').read_text('utf8').splitlines()
if len(FILES) != len(set(FILES)) or any(not (HERE/p).resolve().is_relative_to(HERE) for p in FILES):
    raise ValueError('Invalid source allowlist')

def digest(data):return hashlib.sha256(data).hexdigest()
def notices():
    yield 'LinShu/LICENSE',(HERE/'LICENSE').read_bytes()
    yield 'vulkan/LICENSE-LLVM-OpenMP',(SRC/'vulkan/LICENSE-LLVM-OpenMP').read_bytes()
    for f in (SRC/'engine').glob('*LICENSE'):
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
    engines=json.loads((SRC/'engine.json').read_text('utf8'))
    assert set(engines)=={f.name for f in (SRC/'engine').iterdir()}
    for f,h in engines.items():assert digest((SRC/'engine'/f).read_bytes())==h
    vk=json.loads((SRC/'vulkan.json').read_bytes())
    for f,h in vk.items():assert digest((SRC/'vulkan'/f).read_bytes())==h
    exe=(HERE/'dist/林枢·松间.exe').read_bytes()
    print('EXE',len(exe),digest(exe))
    guide=(HERE/'docs/快速开始.txt').read_text('utf-8-sig').replace('\n','\r\n').encode('utf-8-sig')
    pub={'林枢/林枢.exe':exe,'林枢/public.edition':('LinShu Public '+VERSION+'\r\n').encode(),'林枢/快速开始.txt':guide}
    pub.update({'林枢/licenses/'+name:body for name,body in notices()})
    write(dest/('LinShu-Portable-'+VERSION+'-x64.zip'),pub,digest(exe))
    src={k:(HERE/k).read_bytes() for k in FILES}
    for directory, names in [('engine', engines), ('vulkan', vk)]:
        assert all('src/'+directory+'/'+name in src for name in names)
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

def wizard_art(dst):
    # Reuse the app's forest panorama and icon; no network or system fonts needed.
    from PIL import Image,ImageOps
    w,h=492,942
    sky=Image.open(SRC/'ridge.png').convert('RGB')
    scenery=ImageOps.fit(sky,(w,590),method=Image.Resampling.LANCZOS,centering=(.816,.5))
    panel=Image.new('RGB',(w,h),'#0e3036')
    panel.paste(scenery,(0,h-590))
    mask=Image.new('L',(1,h))
    mask.putdata([round(255*max(0,min(1,(h-y-380)/214))) for y in range(h)])
    panel.paste(Image.new('RGB',panel.size,'#0e3036'),mask=mask.resize(panel.size))
    logo=Image.open(SRC/'linshu.ico').convert('RGBA').resize((174,174),Image.Resampling.LANCZOS)
    panel.paste(logo,((w-logo.width)//2,135),logo)
    panel.save(dst/'wizard.bmp')

def installer():
    from PIL import Image
    dst=HERE/'dist'
    notice=b'\xef\xbb\xbf'+b''.join(b'\r\n\r\n=== '+n.encode()+b' ===\r\n'+b for n,b in notices())
    (dst/'ThirdPartyNotices.txt').write_bytes(notice)
    Image.open(SRC/'linshu.ico').convert('RGBA').save(dst/'icon.png')
    wizard_art(dst)
    nsis=compiler()
    base,_,beta=VERSION.partition('-beta.')
    numeric=base+'.'+(beta or '65535')
    subprocess.run([str(nsis),'/NOCD','/V2','/DVERSION='+VERSION,'/DNUMERIC='+numeric,'scripts/installer.nsi'],cwd=HERE,check=True)
    paths=[dst/('LinShu-'+k+'-'+VERSION+'-x64.'+ext) for k,ext in [('Setup','exe'),('Portable','zip')]]
    paths.append(dst/('LinShu-Source-'+VERSION+'.zip'))
    hashes=''.join(digest(p.read_bytes())+'  '+p.name+'\n' for p in paths)
    (dst/'SHA256SUMS.txt').write_text(hashes,encoding='ascii')
    print(hashes)

if __name__=='__main__':
    build(HERE/'dist')
    installer()
