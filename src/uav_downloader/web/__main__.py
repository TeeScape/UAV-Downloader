"""Run with ``python -m uav_downloader.web``; opt-in, never the CLI default."""
import os
import signal
import threading

from .auth import validate_password, validate_username
from .errors import setup_logging
from .queue import QueueManager
from .server import make_server, validate_token


def main():
    setup_logging()  # UAV_LOG_LEVEL (default INFO); stderr -> journald, secrets masked
    # Validate credentials before creating state or opening a listener.
    raw_user = os.environ.get('UAV_WEB_USER', 'admin')
    raw_pass = os.environ.get('UAV_WEB_PASSWORD')
    raw_token = os.environ.get('UAV_WEB_TOKEN')
    username = validate_username(raw_user)
    password = validate_password(raw_pass) if raw_pass else None
    token = validate_token(raw_token) if raw_token else None
    if password is None and token is None:
        raise ValueError('Set UAV_WEB_PASSWORD (Basic Auth) or UAV_WEB_TOKEN before starting')
    host = os.environ.get('UAV_WEB_HOST', '127.0.0.1')
    port = int(os.environ.get('UAV_WEB_PORT', '8765'))
    if not 1 <= port <= 65535:
        raise ValueError('UAV_WEB_PORT must be 1..65535')
    allowed = os.environ.get('UAV_WEB_ALLOWED_HOSTS', '')
    hosts = {item.strip().lower() for item in allowed.split(',') if item.strip()} or None
    queue = QueueManager(os.environ.get('DOWNLOAD_DIR', '/downloads'),
                         os.environ.get('UAV_WEB_STATE_DIR', '/state'), autostart=False)
    try:
        server = make_server(host, port, token, queue, hosts, username=username, password=password)
        def shutdown(*_args):
            server.on_stopping()
            threading.Thread(target=server.shutdown, daemon=True).start()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, shutdown)
        queue.start()
        print(f'UAV Downloader Admin Web ready (Basic Auth user: {username}). Keep behind VPN/TLS.', flush=True)
        try:
            server.serve_forever(poll_interval=.25)
        finally:
            server.server_close()
    finally:
        queue.close()


if __name__ == '__main__':
    main()
