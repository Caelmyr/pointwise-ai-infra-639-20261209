"""Local entry point for live operations and recorded rollover playback."""
import argparse
import sys

from .control.playback import exercise
from .control.wire import parsed, records, send
from .control.session import Desk
from .inspection.routes import inspect
from .inspection.transcript import verify


def serve(source, sink, mode, desk_factory=Desk):
    desk = desk_factory()
    for line, wire in enumerate(records(source), 1):
        try:
            request = parsed(wire)
            if mode == 'session':
                result = desk.handle(request)
            elif mode == 'run':
                result = {'events': exercise(request, desk_factory)}
            elif mode == 'inspect':
                result = inspect(request)
            else:
                result = verify(request)
        except (ValueError, RecursionError) as error:
            result = {'state': 'invalid', 'line': line, 'error': str(error)}
        send(sink, result, immediate=mode == 'session')


def main(argv=None, desk_factory=Desk):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['session', 'run', 'inspect', 'verify'])
    args = parser.parse_args(argv)
    serve(sys.stdin, sys.stdout, args.mode, desk_factory)


if __name__ == '__main__':
    main()
