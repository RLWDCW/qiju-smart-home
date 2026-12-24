"""下载固定版本的 Qwen GGUF、Windows x64 llama.cpp，并校验 SHA-256。"""
import hashlib
import platform
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "runtime" / "qwen"
MODEL = LOCAL / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
MODEL_SHA = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
BUILD = "b12000"
ARCHIVE = LOCAL / f"llama-{BUILD}-bin-win-vulkan-x64.zip"
ARCHIVE_SHA = "7377042036a1db75639316459accc336e8fd4b772b27ae35f7ce19a66226a95d"
ENGINE = LOCAL / BUILD


def digest(file):
    h = hashlib.sha256()
    with file.open("rb") as f:
        for part in iter(lambda: f.read(2**20), b""):
            h.update(part)
    return h.hexdigest()


def fetch(path, sha, size, urls):
    if path.exists():
        if digest(path) == sha:
            return
        raise RuntimeError(f"已有文件校验不通过，请先移走该文件再重试 {path}")
    tmp = path.with_suffix(path.suffix + ".part")
    for url in urls:
        n = tmp.stat().st_size if tmp.exists() else 0
        try:
            if n >= size:
                n = 0
            print(f"Downloading {path.name} from {url.split('/')[2]} ...", flush=True)
            req = urllib.request.Request(url, headers={"Range": f"bytes={n}-"} if n else {})
            with urllib.request.urlopen(req, timeout=50) as resp:
                if resp.status == 200:
                    n = 0
                elif resp.status != 206 or not resp.headers.get("Content-Range", "").startswith(f"bytes {n}-"):
                    raise OSError("Unexpected download range")
                with tmp.open("ab" if n else "wb") as f:
                    while block := resp.read(1024**2):
                        f.write(block)
                        n += len(block)
                        if n > size:
                            raise OSError("Unexpected download size")
                        if n % (64*1024**2) < len(block):
                            print(f"{100*n/size:.1f}%", flush=True)
            if n == size and digest(tmp) == sha:
                tmp.replace(path)
                print(f"Verified {path.name}", flush=True)
                return
            print(f"Size or checksum mismatch: {n} bytes", flush=True)
        except OSError as e:
            print(f"Download interrupted: {e}", flush=True)
    raise RuntimeError("未完成下载或校验，重新运行可续传。")


def prepare():
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("该自动安装脚本仅支持 Windows x64。")
    LOCAL.mkdir(parents=True, exist_ok=True)
    fetch(ARCHIVE, ARCHIVE_SHA, 37490081, [
        f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{ARCHIVE.name}"])
    with zipfile.ZipFile(ARCHIVE) as z:
        for item in z.infolist():
            if item.is_dir():
                continue
            target = (ENGINE / item.filename).resolve()
            if not target.is_relative_to(ENGINE.resolve()):
                raise RuntimeError("压缩包条目超出目标路径。")
            if not target.exists() or target.stat().st_size != item.file_size or digest(target) != hashlib.sha256(z.read(item)).hexdigest():
                z.extract(item, ENGINE)
    fetch(MODEL, MODEL_SHA, 1117320736, [
        f"https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/{MODEL.name}",
        f"https://modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master/{MODEL.name}"])
    return next(ENGINE.rglob("llama-server.exe"))


if __name__ == "__main__":
    print(prepare())
