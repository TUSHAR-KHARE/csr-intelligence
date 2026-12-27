from . import create_app
import argparse
from werkzeug.serving import WSGIRequestHandler


class LocalRequestHandler(WSGIRequestHandler):
    timeout = 30  # Socket I/O bound, never a dashboard/session deadline.

def main():
    parser = argparse.ArgumentParser(description='Run the local CSR Intelligence dashboard.')
    parser.add_argument('--port', type=int, default=5000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    create_app().run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False,
                     request_handler=LocalRequestHandler)


if __name__ == '__main__':
    main()
