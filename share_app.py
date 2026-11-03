"""Run the local app and publish a temporary HTTPS tunnel without router changes."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent


def healthy(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=2) as response:
            return response.status == 200 and response.read().strip() == b'ok'
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description='Temporary external access for graduation compass')
    parser.add_argument('--port', type=int, default=8501)
    parser.add_argument('--allowed-email', action='append', default=[])
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Port must be between 1024 and 65535.')
    tunnel_binary = ROOT / 'tools' / 'cloudflared.exe'
    if not tunnel_binary.is_file():
        print('Missing tools/cloudflared.exe. See README for the official download link.', flush=True)
        return 1
    runtime = ROOT / 'data'
    runtime.mkdir(exist_ok=True)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    server = tunnel = None
    server_log = None
    try:
        if not healthy(args.port):
            server_log = (runtime / 'shared_app.log').open('a', encoding='utf-8')
            server = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'app.py'),
                '--server.address=127.0.0.1', f'--server.port={args.port}', '--server.headless=true'],
                cwd=ROOT, stdout=server_log, stderr=subprocess.STDOUT, creationflags=flags)
            deadline = time.monotonic() + 35
            while not healthy(args.port):
                if server.poll() is not None or time.monotonic() > deadline:
                    print('App startup failed. Check data/shared_app.log.', flush=True)
                    return 1
                time.sleep(.5)
        print(f'Local app ready: http://127.0.0.1:{args.port}', flush=True)
        command = [str(tunnel_binary), 'tunnel', '--no-autoupdate', '--protocol', 'http2',
                   '--url', f'http://127.0.0.1:{args.port}']
        for email in args.allowed_email:
            command.extend(['--allowed-mail', email])
        tunnel = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=flags)
        print('Creating external HTTPS address. Keep this window and the computer running.', flush=True)
        with (runtime / 'share_tunnel.log').open('w', encoding='utf-8') as log:
            for line in tunnel.stdout:
                log.write(line)
                log.flush()
                match = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', line)
                if match:
                    url = match.group(0)
                    (runtime / 'share_url.txt').write_text(url, encoding='utf-8')
                    print(f'\nSHARE URL: {url}\nPress Ctrl+C to stop sharing.\n', flush=True)
                elif any(word in line for word in ('Registered tunnel connection', 'ERR', 'error', 'Error')):
                    print(line.strip(), flush=True)
        return tunnel.wait()
    except KeyboardInterrupt:
        print('\nSharing stopped.', flush=True)
        return 0
    finally:
        for process in (tunnel, server):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
        if server_log:
            server_log.close()


if __name__ == '__main__':
    raise SystemExit(main())
