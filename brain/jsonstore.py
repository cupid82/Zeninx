"""
Reading and writing the JSON stores, without ever leaving a broken file behind.

The Node app writes `paper-account.json` while this package may be reading it,
and a learning cycle can be interrupted halfway through writing the rulebook.
Both cases produce the same failure if you write in place: a truncated file that
parses as nothing, and a brain with amnesia.

So: writes go to a temporary file in the same directory and are moved into
place with `os.replace`, which is atomic on Windows and POSIX alike. Reads
tolerate a missing file and return the default.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


class StoreError(Exception):
    """A store exists but could not be read. Never raised for a missing file."""


def read_json(path: Path, default: Any = None) -> Any:
    """
    Load `path`, or return `default` if it is not there yet.

    A file that exists but does not parse is an error worth stopping for — it
    means something wrote garbage, and carrying on with `default` would quietly
    discard whatever was in it.
    """
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as err:
        raise StoreError(f'{path.name} is not valid JSON: {err}') from err
    except OSError as err:
        raise StoreError(f'could not read {path.name}: {err}') from err


def write_json(path: Path, payload: Any) -> None:
    """
    Write `payload` to `path` atomically.

    `ensure_ascii=False` keeps the em-dashes and arrows in lesson text readable
    in the file rather than escaped into noise.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    handle = tempfile.NamedTemporaryFile(
        mode='w',
        encoding='utf-8',
        dir=str(path.parent),
        prefix=f'.{path.name}.',
        suffix='.tmp',
        delete=False,
    )
    try:
        with handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False, sort_keys=False)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    except BaseException:
        # Leave the original file untouched if anything went wrong.
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def update_json(path: Path, mutate, default: Any = None) -> Any:
    """Read, hand to `mutate`, write back whatever it returns."""
    current = read_json(path, default)
    updated = mutate(current)
    write_json(path, updated)
    return updated
