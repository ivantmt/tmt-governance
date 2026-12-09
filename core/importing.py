import io
import sys


def open_source(path):
    """A path, or '-' for a spreadsheet piped in on standard input (`docker exec -i ... - < file.xlsx`)."""
    if path == "-":
        return io.BytesIO(sys.stdin.buffer.read())
    return path
