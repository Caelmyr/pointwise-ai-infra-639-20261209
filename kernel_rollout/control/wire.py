"""Bounded line reads for the release desk's long-lived local stream."""
from .receipts import canonical, decode


MAX_LINE = 128 * 1024


def records(source):
    """Recover to the next physical line after a record exceeds the wire limit."""
    while True:
        line = source.readline(MAX_LINE + 2)
        if not line:
            return
        if len(line) > MAX_LINE:
            while line and not line.endswith('\n'):
                line = source.readline(MAX_LINE + 2)
            yield None
            continue
        if len(line.encode('utf-8', errors='surrogateescape')) > MAX_LINE:
            yield None
            continue
        yield line


def parsed(line):
    if line is None:
        raise ValueError('record exceeds 128 KiB')
    try:
        line.encode('utf-8')
    except UnicodeEncodeError as error:
        raise ValueError('record is not valid UTF-8') from error
    return decode(line)


def send(sink, report, immediate=False):
    sink.write(canonical(report) + '\n')
    if immediate:
        sink.flush()
