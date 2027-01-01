"""Run beets to read the library, without following links: they could lead out of it, or round for ever."""

import os

import beets.ui
from beets import util

from . import tags  # noqa: F401  it puts a limit on what the tags may take

_walk = util.sorted_walk


def _inside(path, *args, **kw):
    for where, folders, files in _walk(path, *args, **kw):
        # beets goes on with these same lists, so what is taken from them is not visited.
        for names in (folders, files):
            names[:] = [n for n in names if not os.path.islink(os.path.join(where, n))]
        yield where, folders, files


if __name__ == "__main__":
    util.sorted_walk = _inside
    beets.ui.main()
