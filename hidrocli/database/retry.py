# BSD 2-Clause License

# Copyright (c) 2026, base

# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:

# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.

# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
# SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
# OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""Retry SQLite operations that fail with ``database is locked``."""

import logging
import time
from functools import wraps

from sqlalchemy.exc import OperationalError

logger = logging.getLogger(__name__)


LOCK_ATTEMPTS = 4
"""Total attempts for one locked operation, including the first."""

LOCK_BASE_DELAY = 0.25
"""Base backoff in seconds; each retry waits ``delay * attempt``."""


def is_locked_error(exc) -> bool:
    """Return True when ``exc`` is SQLite's ``database is locked`` error."""

    return "database is locked" in str(exc).lower()


def retry_on_lock(func):
    """Retry a DB operation when SQLite reports a transient lock.

    The decorated function must open and close its own session and be safe to
    run again, so a failed transaction is rolled back before the next attempt.
    """

    @wraps(func)
    def wrapper(*args, **kwargs):
        for attempt in range(1, LOCK_ATTEMPTS + 1):
            try:
                return func(*args, **kwargs)
            except OperationalError as exc:
                if attempt == LOCK_ATTEMPTS or not is_locked_error(exc):
                    raise
                delay = LOCK_BASE_DELAY * attempt
                logger.warning(
                    f"[DB] database is locked during {func.__name__}; "
                    f"retrying in {delay:.2f}s "
                    f"({attempt}/{LOCK_ATTEMPTS - 1})"
                )
                time.sleep(delay)

    return wrapper
