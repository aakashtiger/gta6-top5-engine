"""`python -m studio` starts the local Studio server and opens a browser."""
import argparse
import threading
import webbrowser

import uvicorn

from .api import create_app


def main():
    parser = argparse.ArgumentParser(description='GTA 6 Studio local control room')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    url = f'http://{args.host}:{args.port}/'
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f'Studio running at {url}  (Ctrl+C to stop)')
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level='info')


if __name__ == '__main__':
    main()
