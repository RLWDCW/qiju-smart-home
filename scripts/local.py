"""启动一个仅限回环的 llama.cpp 子进程。主进程退出时关闭该子进程。"""
import argparse
import contextlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.setup_local import MODEL, ROOT, LOCAL, BUILD, prepare

NAME = 'Qwen2.5-1.5B-Instruct-Q4_K_M'


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def find_device(exe):
    info = subprocess.run([exe, '--list-devices'], capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=25)
    lines = re.findall(r'(Vulkan\d+): (.+)', info.stdout + info.stderr)
    for preferred in ('NVIDIA', 'Radeon', 'Intel'):
        for ident, name in lines:
            if preferred in name:
                return ident, name.split(' (')[0]
    return 'none', 'CPU'


@contextlib.contextmanager
def inference(log_name="server.log"):
    exe = prepare()
    port = free_port()
    token = secrets.token_hex(24)
    url = f'http://127.0.0.1:{port}'
    device, hardware = find_device(exe)
    opts = ['--offline', '--model', str(MODEL), '--host', '127.0.0.1', '--port', str(port),
            '--alias', NAME, '--parallel', '1', '--ctx-size', '2048', '--no-webui',
            '--device', device, '--gpu-layers', '0' if device == 'none' else '99',
            '--cache-prompt', '--threads', '4', '--flash-attn', 'auto']
    print(f'{NAME} | llama.cpp {BUILD} | {device} {hardware}', flush=True)
    env = dict(os.environ, LLAMA_API_KEY=token)
    local_env = dict(HOME_LLM_URL=url+'/v1/chat/completions', HOME_LLM_MODEL=NAME,
                     HOME_LLM_KEY=token, HOME_LOCAL_BUILD=BUILD, HOME_LOCAL_DEVICE=hardware)
    old = {k:os.getenv(k) for k in local_env}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with (LOCAL / log_name).open('wb') as log:
        proc = subprocess.Popen([exe]+opts, cwd=exe.parent, stdout=log, stderr=subprocess.STDOUT,
                                env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 100
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    req = urllib.request.Request(url+'/v1/models', headers={'Authorization': 'Bearer '+token})
                    with opener.open(req, timeout=2) as resp:
                        if any(x.get('id') == NAME for x in json.load(resp)['data']):
                            break
                except OSError:
                    pass
                time.sleep(.3)
            else:
                raise RuntimeError(f'本地模型未正常启动，请检查 runtime/qwen/{log_name}。')
            os.environ.update(local_env)
            print('Local inference ready.', flush=True)
            yield
        finally:
            for key, val in old.items():
                if val is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = val
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(6)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--port', type=int, default=8766)
    cli.add_argument('--open', action='store_true')
    cli.add_argument('--benchmark', action='store_true')
    cli.add_argument('--check', action='store_true')
    args = cli.parse_args()
    if not args.benchmark and not args.check:
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',args.port)) == 0:
                url = f'http://127.0.0.1:{args.port}/'
                try:
                    with urllib.request.urlopen(url+'api/state', timeout=2) as r:
                        s = json.load(r)
                    if s.get('local_model') == NAME and args.open:
                        webbrowser.open(url)
                        return
                except (OSError, ValueError, AttributeError):
                    pass
                raise SystemExit(f'Port {args.port} already in use. Choose --port 8767.')
    with inference():
        from engine.decision import decide
        from engine.catalog import INITIAL
        from engine import llm
        start = time.perf_counter()
        llm.generate("把主灯调到55%", INITIAL, timeout=90)
        os.environ['HOME_WARMUP_MS'] = str(round(1000 * (time.perf_counter() - start), 3))
        print("Warmup (ms)", os.environ['HOME_WARMUP_MS'], flush=True)
        if args.check:
            for text in ["现在想看个片子放松放松","日光晃得屏幕看不清","地上好多饼干屑","屋里太热了","我觉得好累，该躺下了",
                         "想看本书，空调设为26度","现在电视开着吗","帮我开一下音响","我想听你讲笑话","家里闷得慌"]:
                result = decide(text, INITIAL, 'llm')
                print(text, result, flush=True)
        elif args.benchmark:
            subprocess.run([sys.executable, '-X', 'utf8', '-u', 'scripts/evaluate.py',
                            '--live', '--dataset', 'data/rooms.csv'], check=True, cwd=ROOT)
        else:
            from server import create_server
            with create_server(args.port, ROOT / 'runtime/local-house.sqlite3') as app:
                url = f'http://127.0.0.1:{app.server_port}/'
                print(f'Smart Home + Qwen | {url} | Ctrl+C to stop', flush=True)
                if args.open:
                    webbrowser.open(url)
                app.serve_forever()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
