"""独立分条讲评核验站的启动入口。

用法（在项目根目录）::

    python3 -B -m commentary.verify_server init --db verify.sqlite3
    python3 -B -m commentary.verify_server serve --host 127.0.0.1 --port 8010 --db verify.sqlite3

启动后首页为 http://127.0.0.1:8010/ 。核验站只需要验单与证条代码，
可以在原证题台（review_fixture.py / web.application）停止后单独运行。
"""

from __future__ import annotations

import argparse
from pathlib import Path
from wsgiref.simple_server import make_server

from web.verify_site import create_verify_app, initialize_verify_database


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='青禾分条讲评独立核验站')
    commands = parser.add_subparsers(dest='command', required=True)
    init_cmd = commands.add_parser('init', help='建核验台数据库')
    serve_cmd = commands.add_parser('serve', help='启动独立核验网页')
    for command in (init_cmd, serve_cmd):
        command.add_argument('--db', type=Path, default=Path('verify.sqlite3'))
    serve_cmd.add_argument('--host', default='127.0.0.1')
    serve_cmd.add_argument('--port', type=int, default=8010)
    args = parser.parse_args(argv)

    initialize_verify_database(args.db)
    if args.command == 'init':
        print(f'核验站数据库已就绪：{args.db}')
        return 0
    with make_server(args.host, args.port, create_verify_app(args.db)) as server:
        print(f'青禾分条讲评核验站 http://{args.host}:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
