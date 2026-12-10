import argparse
import json
from pathlib import Path

from .bridge.application import Quay
from .bridge.service import listen
from .calibrate.contracts import road_scene
from .calibrate.service import benchmark, compare, replay


def demo(quay):
    scene, search = road_scene()
    payload = {'family': 'roadside', 'vectors': scene.ingestion(1), 'max_error': 0.01}
    matrix = compare(dict(payload, search=search))
    _, issued = quay.dispatch('POST', '/publish', dict(payload, encoding='f64'))
    _, session = quay.dispatch('POST', '/lease', {'family': 'roadside', 'client': 'edge-v1'})
    _, result = quay.dispatch('POST', '/read', {'handle': session['handle'], 'search': search})
    return {'candidates': matrix, 'issued': issued, 'reader': result}


def main(arguments=None):
    root = argparse.ArgumentParser(description='Leaf-bucket vector encoding and reader service')
    root.add_argument('--store', type=Path, default=Path('vectorquay.db'))
    modes = root.add_subparsers(dest='mode', required=True)
    modes.add_parser('demo')
    inquiry = modes.add_parser('call')
    inquiry.add_argument('method', choices=['GET', 'POST'])
    inquiry.add_argument('url')
    inquiry.add_argument('data', type=Path, nargs='?')
    web = modes.add_parser('serve')
    web.add_argument('--listen', default='127.0.0.1')
    web.add_argument('--port', type=int, default=21282)
    for operation in ('bench', 'fuzz'):
        tool = modes.add_parser(operation)
        tool.add_argument('--rows', type=int, default=250)
        tool.add_argument('--seed', type=int, default=19)
        tool.add_argument('--trials', type=int, default=8)
    args = root.parse_args(arguments)
    quay = Quay(args.store)
    code = 200
    try:
        if args.mode == 'serve':
            listen(args.store, args.listen, args.port)
            return 0
        if args.mode == 'demo':
            output = demo(quay)
        elif args.mode == 'call':
            message = json.loads(args.data.read_text()) if args.data else {}
            code, output = quay.dispatch(args.method, args.url, message)
        elif args.mode == 'bench':
            output = benchmark(args.rows, args.seed, args.trials)
        else:
            output = replay(args.rows, args.seed, args.trials)
            if not output['unchanged']:
                code = 422
    except (ValueError, OSError) as exc:
        code, output = 400, {'message': str(exc)}
    print(json.dumps(output, allow_nan=False, sort_keys=True))
    return int(code >= 400)


if __name__ == '__main__':
    raise SystemExit(main())
