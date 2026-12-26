"""Maintainer-only CLI. Accept an external key file, never a raw key on the command line."""
import argparse,json
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import model_feed as feed,downloads

def sign(items,version,key,images=None):
    body=dict(entries=items,version=version,schema=1)
    if images is not None:body['images']=images
    sig=key.sign(feed.DOMAIN+feed.canonical(body)).hex()
    raw=feed.canonical(dict(payload=body,signature=sig))+b'\n'
    feed.unpack(raw)
    return raw

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('entries',type=Path)
    parser.add_argument('version',type=int)
    parser.add_argument('--key',type=Path,required=True)
    parser.add_argument('--images',type=Path,help='附加绘画清单，只允许现有工作流')
    args=parser.parse_args()
    secret=args.key.resolve(strict=True)
    if secret.is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error('签名文件必须保存在开发仓库以外。')
    if feed.BUNDLE.exists():
        previous=feed.unpack(feed.read_file(feed.BUNDLE))[0]
        if args.version<=feed.version(previous):parser.error('请递增目录版本号。')
    items=json.loads(feed.read_file(args.entries),object_pairs_hook=feed.pairs)
    key=Ed25519PrivateKey.from_private_bytes(secret.read_bytes())
    data=sign(items,args.version,key,json.loads(feed.read_file(args.images)) if args.images else None)
    downloads.atomic(feed.BUNDLE,data)
    print('Signed and verified',args.version,len(items),'entries')
