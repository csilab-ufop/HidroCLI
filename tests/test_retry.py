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

import pytest

from sqlalchemy.exc import OperationalError

from hidrocli.database import retry as retry_module
from hidrocli.database.retry import LOCK_ATTEMPTS, retry_on_lock


def _locked():
    return OperationalError(
        "SELECT 1", {}, Exception("database is locked")
    )


def _other_error():
    return OperationalError("SELECT 1", {}, Exception("no such table"))


def test_retry_on_lock_retries_locked_operations(monkeypatch):
    calls = []

    @retry_on_lock
    def operation():
        calls.append(True)
        if len(calls) < 2:
            raise _locked()
        return "ok"

    monkeypatch.setattr(retry_module.time, "sleep", lambda seconds: None)

    assert operation() == "ok"
    assert len(calls) == 2


def test_retry_on_lock_gives_up_after_the_limit(monkeypatch):
    calls = []

    @retry_on_lock
    def operation():
        calls.append(True)
        raise _locked()

    monkeypatch.setattr(retry_module.time, "sleep", lambda seconds: None)

    with pytest.raises(OperationalError):
        operation()
    assert len(calls) == LOCK_ATTEMPTS


def test_retry_on_lock_does_not_retry_other_errors(monkeypatch):
    calls = []

    @retry_on_lock
    def operation():
        calls.append(True)
        raise _other_error()

    monkeypatch.setattr(retry_module.time, "sleep", lambda seconds: None)

    with pytest.raises(OperationalError):
        operation()
    assert len(calls) == 1
