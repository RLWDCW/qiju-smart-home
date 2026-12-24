"""在项目内安装 Laya 并获取固定版本的多语言检查点。依赖与模型不会上传指令。"""
import concurrent.futures
import hashlib
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'runtime'
ENV = RUNTIME / 'laya-env'
PYTHON = ENV / 'Scripts/python.exe'
REPO = 'convaiinnovations/laya-multilingual'
REV = 'd271d5625fc09acfb6e28398584275fdbec9134f'
FOLDER = RUNTIME / 'laya-multilingual'
BASE = f'https://huggingface.co/{REPO}/resolve/{REV}/'
FILES = {
    'model.safetensors': (643835514,'9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204'),
    'tokenizer/tokenizer.json': (34363188,'609d8f4c067cd3950f88594c5a802616cea245823836ef5848ee4fc40aab5b6f'),
    'tokenizer/tokenizer_config.json': (502,'424b69444bf7b5809dc2cd2e36d0bd71b8055124dd24274d6db3c655d38205e7'),
    'config.json': (160,'7add7c041b53f7091e65908553af79ab3f077946e5f2312d510ae13b17c7c134'),
    'encoder/config.json': (1938,'83f6916d13ef0f556ac461f28308dc2bffa7ebeadee8ec9e2db5812020ea5bb4'),
    'rl_agent_config.json': (472,'25061739243b617ad88d1219ba6f8a9c86c5881ca28df024fa2d9b3b2fcc30c6'),
}
TORCH_URL='https://download-r2.pytorch.org/whl/cu128/torch-2.9.1%2Bcu128-cp312-cp312-win_amd64.whl'
TORCH_FILE = RUNTIME / 'torch-2.9.1+cu128-cp312-cp312-win_amd64.whl'
CHUNK=32*1024*1024
# Laya 0.6.0 初次加载时会重写分词器元数据。仅此文件接受已核对的兼容格式。
FIXED_TOKENIZER_SHA256='2c0c4d82d4b4bc6b4ac40b2375e067a1645f78b381a9774248d47915f33d751f'


def download(path, url, size, checksum):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        with path.open('rb') as f:
            actual = hashlib.file_digest(f, 'sha256').hexdigest()
            if actual == checksum or (path == FOLDER/'tokenizer/tokenizer_config.json'
                                      and actual == FIXED_TOKENIZER_SHA256):
                return
        raise ValueError(f'Unexpected checksum: {path}')
    parts = path.parent/(path.name+'.pieces')
    parts.mkdir(exist_ok=True)
    def part(i):
        lo,hi=i*CHUNK,min(size,(i+1)*CHUNK)-1
        dest=parts/str(i)
        if dest.exists() and dest.stat().st_size==hi-lo+1:
            return dest
        headers={'Range':f'bytes={lo}-{hi}'} if size>CHUNK else {}
        for attempt in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=70) as r:
                    if headers and (r.status!=206 or not r.headers.get("Content-Range","").startswith(f"bytes {lo}-{hi}/")):
                        raise OSError("Range not supported")
                    with dest.open("wb") as f:
                        shutil.copyfileobj(r,f,1024*1024)
                if dest.stat().st_size==hi-lo+1:
                    return dest
                raise OSError("short response")
            except OSError:
                if attempt==3:
                    raise
                time.sleep(2**attempt)
    count=(size+CHUNK-1)//CHUNK
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        chunks=[]
        for i,p in enumerate(pool.map(part,range(count)),1):
            chunks.append(p)
            if i%5==0 or i==count:
                print(path.name,i,'/',count,flush=True)
    tmp=path.with_suffix(path.suffix+'.part')
    with tmp.open('wb') as output:
        for p in chunks:
            with p.open('rb') as f:
                shutil.copyfileobj(f,output,1024*1024)
    with tmp.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=checksum:
            raise ValueError(f'Checksum mismatch: {path}')
    tmp.replace(path)
    for p in chunks:
        p.unlink()
    parts.rmdir()


def get_model():
    for name, (size, checksum) in FILES.items():
        download(FOLDER / name, BASE+name,size,checksum)


def install():
    if not PYTHON.exists():
        venv.create(ENV,with_pip=True)
    pip=[str(PYTHON),'-m','pip','install','--disable-pip-version-check','--progress-bar','off','--quiet']
    if subprocess.call([str(PYTHON),'-c','import importlib.metadata as m,sys; sys.exit(m.version("torch")!="2.9.1+cu128")'],stderr=subprocess.DEVNULL)!=0:
        download(TORCH_FILE,TORCH_URL,2862033275,'3a01f0b64c10a82d444d9fd06b3e8c567b1158b76b2764b8f51bfd8f535064b0')
        subprocess.run([*pip,str(TORCH_FILE)],check=True)
        TORCH_FILE.unlink()
    subprocess.run([*pip,'-r',str(ROOT/'requirements-laya.txt')],check=True)


if __name__=='__main__':
    if (sys.platform!='win32' or sys.version_info[:2]!=(3,12) or sys.maxsize<=2**32
            or platform.machine().lower() not in ('amd64', 'x86_64')):
        sys.exit('Use 64-bit Python 3.12 on Windows.')
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        model=pool.submit(get_model)
        install()
        model.result()
    print('Laya ready.')
