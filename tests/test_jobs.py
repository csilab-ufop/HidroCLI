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
from unittest.mock import patch, MagicMock

import io
import logging
import threading
import time

from datetime import datetime, timedelta
from queue import Empty, Queue

from requests.exceptions import ChunkedEncodingError, ReadTimeout

import hidrocli.jobs.runner
from hidrocli.config import setup_logger
from hidrocli.webservices import CacheMiss

setup_logger()


def _set_config(monkeypatch, **kwargs):
    """Replace the runner's frozen CONFIG with one field updated."""
    monkeypatch.setattr(
        hidrocli.jobs.runner, "CONFIG",
        hidrocli.jobs.runner.CONFIG._replace(**kwargs),
    )


def _http_error(status, body=None):
    """Build an HTTPError whose response carries ``status`` and optional body."""
    response = MagicMock(status_code=status)
    if body is not None:
        response.json.return_value = body
    return hidrocli.jobs.runner.HTTPError(f"{status}", response=response)


def _rain_period_row(station, start, end):
    """Build a get_period row for Rain with only RegistradorChuva set."""
    return (station, None, None, start, end)


SQL_GRAMMAR_BODY = {
    "status":  "EXPECTATION_FAILED",
    "code":    417,
    "message": "org.hibernate.exception.SQLGrammarException: could not extract ResultSet",
    "items":   None,
}


@patch('hidrocli.jobs.runner.count_client')
@patch('hidrocli.jobs.runner.add_token')
@patch('hidrocli.jobs.runner.update_token')
@patch('hidrocli.jobs.runner.get_credentials')
@patch('hidrocli.jobs.runner.request_token')
@patch('hidrocli.jobs.runner.get_token_model')
def test_get_token_add_new_token(mock_model,  mock_request, mock_creds,
                                 mock_update, mock_add,     mock_count):
    mock_model.return_value   = None
    mock_creds.return_value   = MagicMock(ID="test_id", Password="test_pass")
    mock_request.return_value = ("new_token", datetime.now() + timedelta(hours=1))
    mock_count.return_value   = 0

    result = hidrocli.jobs.runner.get_token()

    mock_model.assert_called_once()
    mock_creds.assert_called_once()
    mock_request.assert_called_once_with("test_id", "test_pass")
    mock_count.assert_called_once()
    mock_update.assert_not_called()
    mock_add.assert_called_once()

    assert result == "new_token"

@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.insert_jobs')
@patch('hidrocli.jobs.runner.count_job')
@pytest.mark.parametrize("job_config", [
    hidrocli.jobs.runner.JobConfig.Base.BASIN,
    hidrocli.jobs.runner.JobConfig.Base.SUB_BASIN,
    hidrocli.jobs.runner.JobConfig.Base.ENTITY,
    hidrocli.jobs.runner.JobConfig.Base.TOWNSHIP,
    hidrocli.jobs.runner.JobConfig.Base.RIVER,
    hidrocli.jobs.runner.JobConfig.Base.STATE,
])
def test_check_base_job(mock_count_jobs, mock_insert_jobs, mock_trigger_job, job_config):
    """TODO"""

    mock_count_jobs.side_effect = [0, 1, 1, 1, 0]
    hidrocli.jobs.runner.check_base_job(job_config)
    mock_insert_jobs.assert_called_once()
    mock_trigger_job.assert_called_once()


INVALID_DATES_PARAMS = [
    (3154001, "2911-12-01 00:00:00", "2026-07-01 00:00:00"),
    (1048002, "1996-12-01 00:00:00", "1977-11-01 00:00:00"),
    (1740000, "2009-01-02 00:00:00", "2009-01-01 00:00:00"),
    (849001,  "1996-12-01 00:00:00", "1985-03-01 00:00:00"),
    (650000,  "1996-12-01 00:00:00", "1982-01-01 00:00:00"),
    (1748006, "1980-09-01 00:00:00", "1980-01-01 00:00:00"),
    (1036042, "1982-09-01 00:00:00", "1973-01-01 00:00:00"),
    (338025,  "1977-03-01 00:00:00", "1931-02-01 00:00:00"),
    (2652043, "1989-07-01 00:00:00", "1987-08-01 00:00:00"),
    (2950036, "1966-01-02 00:00:00", "1966-01-01 00:00:00"),
    (2056005, "2018-01-02 00:00:00", "2018-01-01 00:00:00"),
]

@pytest.mark.parametrize("station_code, start_date, end_date", INVALID_DATES_PARAMS)
def test_process_period_returns_no_job_for_invalid_dates(station_code, start_date, end_date):
    """Invalid planning dates must not create a CORRUPTED job."""

    from hidrocli.jobs.runner import JobConfig, process_period
    result = process_period(station_code, start_date, end_date, JobConfig.Series.RAIN)

    assert result == []


def test_process_period_returns_no_job_for_future_date():
    """A future start date must not create a CORRUPTED job."""

    from hidrocli.jobs.runner import JobConfig, process_period
    future_date = (datetime.today() + timedelta(days=365)).strftime("%Y-%m-%d %H:%M:%S")
    result = process_period(123456, future_date, "2020-01-01 00:00:00", JobConfig.Series.RAIN)

    assert result == []


@pytest.mark.parametrize("start_date, end_date", [
    ("1970-09-01 00:00:00", "1970-12-01 00:00:00"),
    ("1970-09-01 00:00:00", "1970-09-01 00:00:00"),
])
def test_process_period_creates_same_year_job(start_date, end_date):
    """Periods shorter than a year must still produce one job."""

    from hidrocli.jobs.runner import JobConfig, process_period
    result = process_period(123456, start_date, end_date, JobConfig.Series.RAIN)

    assert len(result) == 1
    assert result[0].Status == JobConfig.Status.PENDING.value
    assert result[0].FromDate == datetime.strptime(start_date, "%Y-%m-%d %H:%M:%S")
    assert result[0].ToDate   == datetime.strptime(end_date, "%Y-%m-%d %H:%M:%S")


def _load_json_file(job_config):
    with open(f'./tests/fixtures/{job_config}.json') as f:
        import json;
        return json.load(f)


@pytest.mark.parametrize("job_config", [
    hidrocli.jobs.runner.JobConfig.Series.RAIN,
])
def test_filter_repeated_series_items(job_config):
    items = hidrocli.jobs.runner.normalize_items(str(job_config), _load_json_file(job_config))
    filtered = hidrocli.jobs.runner.filter_repeated_series_items(job_config, items)
    assert len(items) != len(filtered)


@patch('hidrocli.jobs.runner.process_period')
def test_create_series_jobs_inserts_in_chunks(mock_period, monkeypatch):
    _set_config(monkeypatch, MAX_WORKERS=2, BATCH_SIZE=3)
    monkeypatch.setattr(hidrocli.jobs.runner, "BULK_SIZE", 3)

    def fake_period(station, start, end, job_config):
        return [
            hidrocli.jobs.runner.SeriesJobs(
                HidroTable=job_config,
                StationID=station,
                FromDate=datetime(2020, 1, 1),
                ToDate=datetime(2021, 1, 1),
                Status=1,
            )
            for _ in range(2)
        ]

    mock_period.side_effect = fake_period

    chunks = []
    monkeypatch.setattr(
        hidrocli.jobs.runner, "insert_jobs_bulk",
        lambda jobs: chunks.append(len(jobs)),
    )

    stations = [
        [station, "2020-01-01 00:00:00", "2021-01-01 00:00:00"]
        for station in range(1, 6)
    ]
    hidrocli.jobs.runner.create_series_jobs(
        stations, hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    assert sum(chunks) == 10
    assert len(chunks) > 1
    assert all(size <= 4 for size in chunks)


@pytest.mark.parametrize("recent_first", [False, True])
@patch('hidrocli.jobs.runner.count_job_by_status', return_value=[])
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.db_writer')
@patch('hidrocli.jobs.runner.handle_job_request')
@patch('hidrocli.jobs.runner.iter_jobs')
def test_trigger_job_streams_jobs(mock_iter, mock_handle, mock_writer,
                                  mock_queue, mock_count, monkeypatch,
                                  recent_first):
    mock_iter.return_value = iter([
        MagicMock(ID=index) for index in range(20)
    ])
    _set_config(
        monkeypatch, MAX_WORKERS=2, BATCH_SIZE=5,
        RECENT_FIRST=recent_first,
    )

    hidrocli.jobs.runner.trigger_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, ["filter"], 20
    )

    assert mock_handle.call_count == 20
    mock_iter.assert_called_once_with(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, ["filter"], 5,
        recent_first=recent_first,
    )
    mock_queue.put.assert_called_once()


@patch('hidrocli.jobs.runner.count_job_by_status', return_value=[])
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.db_writer')
@patch('hidrocli.jobs.runner._make_progress_bar')
@patch('hidrocli.jobs.runner._AdaptiveLimiter')
@patch('hidrocli.jobs.runner.handle_job_request')
@patch('hidrocli.jobs.runner.iter_jobs')
def test_trigger_job_caps_limiter_to_total(
        mock_iter, mock_handle, mock_limiter_cls, mock_bar,
        mock_writer, mock_queue, mock_count, monkeypatch):
    mock_iter.return_value = iter([MagicMock(ID=1)])
    bar = mock_bar.return_value
    bar.disable = False
    bar.format_dict = {"n": 0, "total": 1, "elapsed": 0, "rate": None}
    limiter = mock_limiter_cls.return_value
    limiter.pause_until = 0.0

    _set_config(monkeypatch, MAX_WORKERS=256, BATCH_SIZE=5, READ_JSON=False)

    hidrocli.jobs.runner.trigger_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, [], 1
    )

    _, kwargs = mock_limiter_cls.call_args
    assert kwargs["initial"] == 1
    assert kwargs["maximum"] == 1


def test_adaptive_limiter_grows_and_halves():
    limiter = hidrocli.jobs.runner._AdaptiveLimiter(initial=4, maximum=8)

    assert limiter.limit == 4
    assert limiter.slow_start is True

    # Slow start doubles the limit once a full window succeeds.
    for _ in range(4):
        limiter.success()
    assert limiter.limit == 8

    limiter.success()
    assert limiter.limit == 8

    # A throttle halves and switches to additive growth.
    limiter.throttled()
    assert limiter.limit == 4
    assert limiter.slow_start is False
    assert limiter.pause_until > 0

    for _ in range(hidrocli.jobs.runner.ADAPTIVE_INCREASE_AFTER):
        limiter.success()
    assert limiter.limit == 5


def test_throttle_sets_persistent_pause(monkeypatch):
    monkeypatch.setattr(hidrocli.jobs.runner, "_limiter", None)
    monkeypatch.setattr(hidrocli.jobs.runner, "_throttle_until", 0.0)

    hidrocli.jobs.runner._throttle()

    assert hidrocli.jobs.runner._throttle_until > time.monotonic()


@patch('hidrocli.jobs.runner.time.sleep')
def test_wait_throttle_sleeps(mock_sleep, monkeypatch):
    monkeypatch.setattr(
        hidrocli.jobs.runner, "_throttle_until",
        time.monotonic() + 10,
    )

    hidrocli.jobs.runner._wait_throttle()

    mock_sleep.assert_called_once()


def test_progress_renders_bar_stats_and_throttle(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(hidrocli.jobs.runner, "_interactive", lambda: True)
    monkeypatch.setattr(hidrocli.jobs.runner.sys, "stderr", stream)

    limiter = hidrocli.jobs.runner._AdaptiveLimiter(initial=4, maximum=8)
    limiter.limit = 8
    limiter.errors = 2
    limiter.pause_until = time.monotonic() + 1.0

    bar = hidrocli.jobs.runner._make_progress_bar(1, "Request")
    bar.update(1)
    bar.set_postfix_str(hidrocli.jobs.runner._bar_stats(
        bar, "Jobs", "job", limiter=limiter, throttle=1.0
    ), refresh=True)
    bar.close()

    output = stream.getvalue()
    assert "Request:" in output
    assert "Jobs 1/1" in output
    assert "limiter 8/8" not in output
    assert "Workers: 8/8" in output
    assert "Errors: 2" in output
    assert "throttle 1.0s" in output


def test_cache_miss_counter_only_in_read_json(monkeypatch):
    import hidrocli.jobs.runner as runner

    _set_config(monkeypatch, READ_JSON=True)
    runner._reset_request_errors()
    runner._record_cache_miss()
    assert runner._cache_miss_count() == 1

    _set_config(monkeypatch, READ_JSON=False)
    runner._record_cache_miss()
    runner._record_cache_hit()
    assert runner._cache_miss_count() == 1
    assert runner._cache_hit_count() == 0
    runner._reset_request_errors()

    _set_config(monkeypatch, READ_JSON=True)
    runner._record_cache_hit()
    assert runner._cache_hit_count() == 1
    runner._reset_request_errors()


def test_bar_stats_shows_updated_and_static_workers():
    bar = MagicMock()
    bar.format_dict = {
        "n": 1, "total": 1, "elapsed": 0, "rate": None,
    }

    text = hidrocli.jobs.runner._bar_stats(
        bar, "Stations", "station", created=2, updated=3, workers=4, errors=2,
    )

    assert "jobs created: 2" in text
    assert "jobs updated: 3" in text
    assert "Workers: 4/4" in text
    assert "errors 2" in text


def test_bar_stats_shows_cache_counters():
    bar = MagicMock()
    bar.format_dict = {
        "n": 1, "total": 1, "elapsed": 0, "rate": None,
    }

    text = hidrocli.jobs.runner._bar_stats(
        bar, "Jobs", "job", workers=4, errors=2,
        cache_hits=5, cache_misses=3, cached=True,
    )

    assert "Threads: 4" in text
    assert "Workers:" not in text
    assert "Cache Hit/Miss: 5/3" in text
    assert "API Errors" not in text


def test_shutdown_signal_sets_event_and_exit_code():
    import signal

    import hidrocli.jobs.runner as runner

    runner._reset_shutdown_state()
    try:
        runner._handle_shutdown(signal.SIGINT, None)
        assert runner.shutdown_requested() is True
        assert runner.shutdown_exit_code() == 0
        runner._mark_shutdown_incomplete()
        assert runner.shutdown_exit_code() == 130
    finally:
        runner._reset_shutdown_state()

    try:
        runner._handle_shutdown(signal.SIGTERM, None)
        assert runner.shutdown_exit_code() == 0
        runner._mark_shutdown_incomplete()
        assert runner.shutdown_exit_code() == 143
    finally:
        runner._reset_shutdown_state()


def test_shutdown_signal_treats_tstp_as_stop():
    import signal

    import hidrocli.jobs.runner as runner

    runner._reset_shutdown_state()
    try:
        runner._handle_shutdown(signal.SIGTSTP, None)
        assert runner.shutdown_requested() is True
        assert runner.shutdown_exit_code() == 0
        runner._mark_shutdown_incomplete()
        assert runner.shutdown_exit_code() == 148
    finally:
        runner._reset_shutdown_state()


def test_shutdown_tstp_resumes_the_process_group(monkeypatch):
    import signal

    import hidrocli.jobs.runner as runner

    calls = []
    monkeypatch.setattr(
        runner, "_resume_process_group", lambda: calls.append(True)
    )
    runner._reset_shutdown_state()
    try:
        runner._handle_shutdown(signal.SIGINT, None)
        assert calls == []
        runner._reset_shutdown_state()
        runner._handle_shutdown(signal.SIGTSTP, None)
        assert calls == [True]
    finally:
        runner._reset_shutdown_state()


def test_shutdown_remaining_uses_the_signal_deadline():
    import hidrocli.jobs.runner as runner

    runner._reset_shutdown_state()
    try:
        assert runner._shutdown_remaining() is None
        runner._SHUTDOWN_EVENT.set()
        remaining = runner._shutdown_remaining()
        assert 0 < remaining <= runner.SHUTDOWN_GRACE_SECONDS
    finally:
        runner._reset_shutdown_state()


def test_shutdown_watchdog_forces_exit(monkeypatch):
    import signal

    import hidrocli.jobs.runner as runner

    runner._reset_shutdown_state()
    try:
        runner._SHUTDOWN_EVENT.set()
        runner._SHUTDOWN_SIGNAL = signal.SIGINT
        runner._SHUTDOWN_GENERATION = 7
        monkeypatch.setattr(runner, "SHUTDOWN_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(runner, "SHUTDOWN_HARD_MARGIN", 0.0)
        forced = []
        monkeypatch.setattr(
            runner, "_force_exit",
            lambda code, message=None: forced.append(code),
        )

        runner._shutdown_watchdog(6)
        assert forced == []

        runner._shutdown_watchdog(7)
        assert forced == [130]
    finally:
        runner._reset_shutdown_state()


def test_force_exit_clears_progress_line(monkeypatch):
    import hidrocli.jobs.runner as runner

    class TTY:
        def isatty(self):
            return True

        def flush(self):
            pass

    writes = []
    exits = []
    monkeypatch.setattr(runner.sys, "stderr", TTY())
    monkeypatch.setattr(
        runner.os, "write", lambda fd, data: writes.append((fd, data))
    )
    monkeypatch.setattr(runner.os, "_exit", lambda code: exits.append(code))

    runner._force_exit(0, "Interrupted")

    assert writes == [(2, b"\rInterrupted\x1b[K\n")]
    assert exits == [0]


def test_force_exit_plain_message_when_redirected(monkeypatch):
    import hidrocli.jobs.runner as runner

    class Pipe:
        def isatty(self):
            return False

        def flush(self):
            pass

    writes = []
    exits = []
    monkeypatch.setattr(runner.sys, "stderr", Pipe())
    monkeypatch.setattr(
        runner.os, "write", lambda fd, data: writes.append((fd, data))
    )
    monkeypatch.setattr(runner.os, "_exit", lambda code: exits.append(code))

    runner._force_exit(0, "Interrupted")

    assert writes == [(2, b"Interrupted\n")]
    assert exits == [0]


@patch('hidrocli.jobs.runner.count_job_by_status', return_value=[])
@patch('hidrocli.jobs.runner.db_writer')
@patch('hidrocli.jobs.runner.iter_jobs', return_value=iter([]))
@patch('hidrocli.jobs.runner._make_progress_bar')
def test_trigger_job_shutdown_full_writer_queue_exits_clean(
        mock_bar, mock_iter, mock_writer, mock_count, monkeypatch):
    """A full writer queue during shutdown must not block the main thread."""

    import time

    import hidrocli.jobs.runner as runner

    runner._reset_shutdown_state()
    _set_config(monkeypatch, MAX_WORKERS=1, BATCH_SIZE=1, READ_JSON=False)
    bar = mock_bar.return_value
    bar.disable = True
    bar.format_dict = {"n": 0, "total": 0, "elapsed": 0, "rate": None}
    queue = Queue(maxsize=1)
    queue.put("occupied")
    monkeypatch.setattr(runner, "write_queue", queue)
    forced = []

    def force_exit(code, message=None):
        forced.append((code, message))
        raise SystemExit(code)

    monkeypatch.setattr(runner, "_force_exit", force_exit)
    try:
        runner._SHUTDOWN_EVENT.set()
        runner._SHUTDOWN_DEADLINE = time.monotonic() - 1
        with pytest.raises(SystemExit):
            runner.trigger_job(
                runner.JobConfig.Series.RAIN, [], 0
            )
    finally:
        runner._reset_shutdown_state()

    assert forced[0][0] == 0
    assert "queue full" in forced[0][1]



@patch('hidrocli.jobs.runner.count_job_by_status', return_value=[])
@patch('hidrocli.jobs.runner.db_writer')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.iter_jobs')
@patch('hidrocli.jobs.runner._make_progress_bar')
def test_trigger_job_stops_scheduling_after_shutdown(
        mock_bar, mock_iter, mock_queue, mock_writer, mock_count,
        monkeypatch):
    import hidrocli.jobs.runner as runner

    runner._reset_shutdown_state()
    bar = mock_bar.return_value
    bar.disable = True
    bar.format_dict = {"n": 0, "total": 1, "elapsed": 0, "rate": None}
    mock_iter.return_value = iter([MagicMock(ID=1)])
    _set_config(monkeypatch, MAX_WORKERS=1, BATCH_SIZE=10)
    runner._SHUTDOWN_EVENT.set()

    try:
        runner.trigger_job(
            runner.JobConfig.Series.RAIN, [], 1
        )
    finally:
        runner._reset_shutdown_state()

    mock_iter.assert_called_once()
    mock_queue.put.assert_called()


@patch('hidrocli.jobs.runner.count_job_by_status', return_value=[])
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.db_writer')
@patch('hidrocli.jobs.runner._bar_stats', return_value="")
@patch('hidrocli.jobs.runner._AdaptiveLimiter')
@patch('hidrocli.jobs.runner._make_progress_bar')
@patch('hidrocli.jobs.runner.handle_job_request')
@patch('hidrocli.jobs.runner.iter_jobs')
def test_trigger_job_read_json_shows_static_workers(
        mock_iter, mock_handle, mock_bar_factory, mock_limiter_cls,
        mock_stats, mock_writer, mock_queue, mock_count, monkeypatch):
    mock_iter.return_value = iter([MagicMock(ID=index) for index in range(4)])
    bar = mock_bar_factory.return_value
    bar.disable = True
    monkeypatch.setattr(hidrocli.jobs.runner, "_thread_limit", lambda: 8)
    _set_config(monkeypatch, MAX_WORKERS=4, BATCH_SIZE=5, READ_JSON=True)

    hidrocli.jobs.runner.trigger_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, [], 4
    )

    mock_limiter_cls.assert_not_called()
    assert mock_stats.call_args.kwargs["limiter"] is None
    assert mock_stats.call_args.kwargs["workers"] == 4
    assert mock_stats.call_args.kwargs["errors"] == 0
    assert mock_stats.call_args.kwargs["cached"] is True
    assert mock_stats.call_args.kwargs["cache_hits"] == 0
    assert mock_stats.call_args.kwargs["cache_misses"] == 0
    for call in mock_stats.call_args_list:
        assert call.kwargs["limiter"] is None
        assert call.kwargs["workers"] == 4
        assert call.kwargs["errors"] == 0
        assert call.kwargs["cached"] is True


@patch('hidrocli.jobs.runner.count_job_by_status', return_value=[(4, 2), (5, 1)])
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.db_writer')
@patch('hidrocli.jobs.runner.handle_job_request')
@patch('hidrocli.jobs.runner.iter_jobs', return_value=iter([]))
@patch('hidrocli.jobs.runner._make_progress_bar')
def test_trigger_job_summary_includes_empty(
        mock_bar, mock_iter, mock_handle, mock_writer, mock_queue, mock_count,
        monkeypatch):
    bar = mock_bar.return_value
    bar.disable = True
    bar.format_dict = {"n": 0, "total": 0, "elapsed": 0, "rate": None}
    messages = []
    monkeypatch.setattr(
        hidrocli.jobs.runner, "_announce",
        lambda message, idle=False: messages.append(message),
    )
    _set_config(monkeypatch, MAX_WORKERS=1, BATCH_SIZE=5, READ_JSON=True)

    hidrocli.jobs.runner.trigger_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, [], 0
    )

    assert any("Completed: 2, Empty: 1" in message for message in messages)
    assert any("Cache Hit/Miss: 0/0" in message for message in messages)


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data',
       side_effect=CacheMiss("missing payload"))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_cache_only_miss_leaves_pending(
        mock_token, mock_request, mock_queue, monkeypatch):
    """A cache-only miss leaves the job PENDING and counts no API error."""

    _set_config(monkeypatch, READ_JSON=True)
    hidrocli.jobs.runner._reset_request_errors()
    job = MagicMock()
    job.ID      = 42
    job.Status  = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(
        job, hidrocli.jobs.runner.JobConfig.Series.RAIN,
        read_json=True, allow_api_fallback=False,
    )

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0
    mock_queue.put.assert_not_called()
    assert hidrocli.jobs.runner._request_error_count() == 0
    assert mock_request.call_args.kwargs["allow_api_fallback"] is False


@patch('hidrocli.jobs.runner._announce')
@patch('hidrocli.jobs.runner.create_job_filters', return_value=[])
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.count_job', side_effect=[10, 3])
def test_trigger_jobs_cached_runs_cache_then_api(
        mock_count, mock_trigger, mock_filters, mock_announce, monkeypatch):
    """Cached runs process the cache first, then request only the misses."""

    _set_config(monkeypatch, READ_JSON=True)

    hidrocli.jobs.runner.trigger_jobs(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, 0
    )

    assert mock_filters.call_args.args[1] == [
        hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    ]
    assert mock_trigger.call_count == 2
    cache_call, api_call = mock_trigger.call_args_list

    assert cache_call.args == (
        hidrocli.jobs.runner.JobConfig.Series.RAIN, [], 10
    )
    assert cache_call.kwargs == {
        "read_json": True,
        "allow_api_fallback": False,
        "label": "Cache",
    }
    assert api_call.args == (
        hidrocli.jobs.runner.JobConfig.Series.RAIN, [], 3
    )
    assert api_call.kwargs == {"read_json": False, "label": "Request"}


@patch('hidrocli.jobs.runner._announce')
@patch('hidrocli.jobs.runner.create_job_filters', return_value=[])
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.count_job', side_effect=[10, 0])
def test_trigger_jobs_cached_skips_api_without_misses(
        mock_count, mock_trigger, mock_filters, mock_announce, monkeypatch):
    """A fully cached run does not start the API pass."""

    _set_config(monkeypatch, READ_JSON=True)

    hidrocli.jobs.runner.trigger_jobs(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, 0
    )

    mock_trigger.assert_called_once()
    assert mock_trigger.call_args.kwargs["read_json"] is True


@patch('hidrocli.jobs.runner._announce')
@patch('hidrocli.jobs.runner.create_job_filters', return_value=[])
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.count_job', return_value=10)
def test_trigger_jobs_cached_shutdown_skips_api(
        mock_count, mock_trigger, mock_filters, mock_announce, monkeypatch):
    """Interrupting the cache pass leaves the remaining jobs for the next run."""

    import hidrocli.jobs.runner as runner

    _set_config(monkeypatch, READ_JSON=True)
    runner._reset_shutdown_state()

    def stop_after_cache(*args, **kwargs):
        runner._SHUTDOWN_EVENT.set()

    mock_trigger.side_effect = stop_after_cache
    try:
        runner.trigger_jobs(runner.JobConfig.Series.RAIN, 0)
    finally:
        runner._reset_shutdown_state()

    mock_trigger.assert_called_once()
    assert mock_trigger.call_args.kwargs["read_json"] is True
    assert any(
        "skipping the API pass" in str(call)
        for call in mock_announce.call_args_list
    )


def _writer_message(job_config, *, job=None, items=None, worker_time=0.0,
                    stop_signal=False):
    """Build one queue item consumed by the writer thread."""

    return hidrocli.jobs.runner.QueueData(
        job_config=job_config,
        job=job,
        items=items,
        worker_time=worker_time,
        stop_signal=stop_signal,
    )


def _drain_writer(monkeypatch, messages, *, interactive=False, write=None):
    """Run ``db_writer`` to completion over preloaded queue messages."""

    queue = Queue()
    for message in messages:
        queue.put(message)

    calls = []
    if write is None:
        def write(job_config, jobs, items):
            calls.append((job_config, list(jobs), list(items)))
            return 0.0

    monkeypatch.setattr(hidrocli.jobs.runner, "write_queue", queue)
    monkeypatch.setattr(hidrocli.jobs.runner, "write_data", write)
    hidrocli.jobs.runner.db_writer(interactive=interactive)

    assert queue.unfinished_tasks == 0
    return calls


def test_db_writer_flushes_batched_jobs_and_data(monkeypatch):
    config = hidrocli.jobs.runner.JobConfig.Series.RAIN
    job = MagicMock()
    first = {"RegistroID": 1}
    second = {"RegistroID": 2}

    calls = _drain_writer(monkeypatch, [
        _writer_message(config, job=job, items=[first], worker_time=0.4),
        _writer_message(config, items=[second], worker_time=0.2),
        _writer_message(config, stop_signal=True),
    ])

    assert calls == [(config, [job], [first, second])]


@pytest.mark.parametrize("config, size", [
    (hidrocli.jobs.runner.JobConfig.Base.STATION, None),
    (hidrocli.jobs.runner.JobConfig.Series.RAIN, 1),
])
def test_db_writer_flushes_per_write_size(monkeypatch, config, size):
    """Base jobs flush each response; a reached threshold flushes too."""

    if size is not None:
        monkeypatch.setitem(hidrocli.jobs.runner.WRITE_SIZES, config, size)
    first_job, second_job = MagicMock(), MagicMock()

    calls = _drain_writer(monkeypatch, [
        _writer_message(config, job=first_job, items=[{"ID": 1}]),
        _writer_message(config, job=second_job, items=[{"ID": 2}]),
        _writer_message(config, stop_signal=True),
    ])

    assert calls == [
        (config, [first_job], [{"ID": 1}]),
        (config, [second_job], [{"ID": 2}]),
        (config, [], []),
    ]


def test_db_writer_flushes_partial_batch_when_idle(monkeypatch):
    """A timeout with buffered rows writes them instead of waiting."""

    config = hidrocli.jobs.runner.JobConfig.Series.RAIN
    queue = MagicMock()
    queue.get.side_effect = [
        _writer_message(config, items=[{"ID": 1}]),
        Empty(),
        Empty(),
        _writer_message(config, stop_signal=True),
    ]
    calls = []

    def write(job_config, jobs, items):
        calls.append((job_config, list(jobs), list(items)))
        return 0.0

    monkeypatch.setattr(hidrocli.jobs.runner, "write_queue", queue)
    monkeypatch.setattr(hidrocli.jobs.runner, "write_data", write)

    hidrocli.jobs.runner.db_writer(interactive=True)

    assert calls == [
        (config, [], [{"ID": 1}]),
        (config, [], []),
    ]
    assert queue.task_done.call_count == 2


def test_write_sizes_per_dataset():
    sizes = hidrocli.jobs.runner.WRITE_SIZES
    config = hidrocli.jobs.runner.JobConfig
    assert sizes[config.Base.STATION] == 1
    assert sizes[config.Series.RAIN] == 5_000
    assert sizes[config.Series.DISCHARGE_FLOW] == 10_000
    assert sizes[config.Series.DISCHARGE_SUMMARY] == 8_000
    assert sizes[config.Series.SEDIMENTS] == 10_000
    assert sizes[config.Telemetry.TELEMETRY] == 20_000


def test_db_writer_non_interactive_logs_progress_and_summary(
        monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="hidrocli.jobs.runner")
    monkeypatch.setattr(hidrocli.jobs.runner, "PROGRESS_INTERVAL", 0.0)
    config = hidrocli.jobs.runner.JobConfig.Series.RAIN

    calls = _drain_writer(monkeypatch, [
        _writer_message(config, items=[{"ID": 1}], worker_time=0.5),
        _writer_message(config, stop_signal=True),
    ])

    assert calls == [(config, [], [{"ID": 1}])]
    messages = [record.getMessage() for record in caplog.records]
    assert any("1 rows, 0 jobs" in message for message in messages)
    assert any(
        "worker /" in message and "writer" in message for message in messages
    )


def test_db_writer_interactive_skips_progress_logs(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="hidrocli.jobs.runner")
    monkeypatch.setattr(hidrocli.jobs.runner, "PROGRESS_INTERVAL", 0.0)
    config = hidrocli.jobs.runner.JobConfig.Series.RAIN

    _drain_writer(
        monkeypatch,
        [
            _writer_message(config, items=[{"ID": 1}], worker_time=0.5),
            _writer_message(config, stop_signal=True),
        ],
        interactive=True,
    )

    assert [
        record for record in caplog.records
        if record.name == "hidrocli.jobs.runner"
        and record.levelno >= logging.INFO
    ] == []


def test_db_writer_drains_after_write_failure(monkeypatch, caplog):
    caplog.set_level(logging.ERROR, logger="hidrocli.jobs.runner")
    config = hidrocli.jobs.runner.JobConfig.Series.RAIN
    monkeypatch.setitem(hidrocli.jobs.runner.WRITE_SIZES, config, 1)
    attempts = []

    def broken_write(job_config, jobs, items):
        attempts.append((job_config, list(jobs), list(items)))
        raise RuntimeError("disk full")

    calls = _drain_writer(
        monkeypatch,
        [
            _writer_message(config, items=[{"ID": 1}]),
            _writer_message(config, items=[{"ID": 2}]),
            _writer_message(config, stop_signal=True),
        ],
        write=broken_write,
    )

    assert calls == []
    assert attempts == [(config, [], [{"ID": 1}])]
    assert "disk full" in caplog.text


def test_db_writer_exits_when_final_flush_fails(monkeypatch, caplog):
    """A failed stop-signal write must end the writer instead of blocking."""

    caplog.set_level(logging.ERROR, logger="hidrocli.jobs.runner")
    config = hidrocli.jobs.runner.JobConfig.Series.RAIN
    attempts = []

    def broken_write(job_config, jobs, items):
        attempts.append((job_config, list(jobs), list(items)))
        raise RuntimeError("disk full")

    queue = Queue()
    queue.put(_writer_message(config, items=[{"ID": 1}]))
    queue.put(_writer_message(config, stop_signal=True))
    monkeypatch.setattr(hidrocli.jobs.runner, "write_queue", queue)
    monkeypatch.setattr(hidrocli.jobs.runner, "write_data", broken_write)

    worker = threading.Thread(
        target=hidrocli.jobs.runner.db_writer, daemon=True
    )
    worker.start()
    worker.join(timeout=2)

    assert not worker.is_alive()
    assert attempts == [(config, [], [{"ID": 1}])]
    assert "disk full" in caplog.text


@patch('hidrocli.jobs.runner.trigger_jobs')
@patch('hidrocli.jobs.runner.update_series_job')
@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.create_series_jobs')
@patch('hidrocli.jobs.runner.get_station_ids', return_value={2})
@patch('hidrocli.jobs.runner.get_period')
def test_check_series_job_unifies_created_and_updated_counts(
        mock_period, mock_station_ids, mock_create, mock_update_windows,
        mock_update, mock_trigger, monkeypatch):
    mock_period.return_value.all.return_value = [
        _rain_period_row(1, datetime(2000, 1, 1), datetime(2010, 1, 1)),
        _rain_period_row(2, datetime(2001, 1, 1), datetime(2011, 1, 1)),
    ]
    _set_config(
        monkeypatch,
        STATIONS=[], INITIAL_DATE=datetime(2005, 1, 1),
        FINAL_DATE=datetime(2008, 1, 1),
    )

    def fake_create(rows, job_config, bar=None, stats=None):
        stats["created"] += len(rows)
        return len(rows)

    def fake_update(job_config, rows, bar=None, stats=None):
        stats["updated"] += 2
        return 2, 0

    mock_create.side_effect = fake_create
    mock_update_windows.side_effect = fake_update

    descs = []
    stats_calls = []
    bar = MagicMock()
    monkeypatch.setattr(
        hidrocli.jobs.runner, "_make_progress_bar",
        lambda total, desc: descs.append(desc) or bar,
    )
    monkeypatch.setattr(
        hidrocli.jobs.runner, "_bar_stats",
        lambda *args, **kwargs: stats_calls.append(kwargs) or "",
    )

    hidrocli.jobs.runner.check_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    assert descs == ["Check"]
    assert stats_calls[-1]["created"] == 1
    assert stats_calls[-1]["updated"] == 2
    bar.close.assert_called_once()


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data')
@patch('hidrocli.jobs.runner.get_token')
@pytest.mark.parametrize("save_json", [True, False])
@pytest.mark.parametrize("read_json", [True, False])
def test_handle_job_request_passes_json_flags(
        mock_token, mock_request, mock_queue,
        monkeypatch, save_json, read_json):
    _set_config(monkeypatch, SAVE_JSON=save_json, READ_JSON=read_json, JSON_DIR="custom/json")
    mock_request.return_value = (True, [])
    job = MagicMock()
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(
        job, hidrocli.jobs.runner.JobConfig.Base.BASIN
    )

    assert mock_request.call_args.kwargs == {
        "save_json": save_json,
        "json_dir":  "custom/json",
        "read_json": read_json,
        "on_cache_hit": hidrocli.jobs.runner._record_cache_hit,
        "on_cache_miss": hidrocli.jobs.runner._record_cache_miss,
        "allow_api_fallback": True,
    }


@pytest.mark.parametrize("config", [
    hidrocli.jobs.runner.JobConfig.Base.BASIN,
    hidrocli.jobs.runner.JobConfig.Series.RAIN,
    hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY,
])
@pytest.mark.parametrize("items", [[], {}])
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data')
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_marks_empty(mock_token, mock_request, mock_queue,
                                        config, items):
    """A successful response without items marks the job EMPTY."""

    mock_request.return_value = (True, items)
    job = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.EMPTY.value
    assert job.Retries == 0
    if isinstance(config, hidrocli.jobs.runner.JobConfig.Base):
        assert isinstance(job.LastCheck, datetime)
    queued = mock_queue.put.call_args.args[0]
    assert queued.items == []
    assert queued.job.Status == hidrocli.jobs.runner.JobConfig.Status.EMPTY.value


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', return_value=(True, [{}]))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_keeps_invalid_payload_failed(
        mock_token, mock_request, mock_queue):
    """Non-empty payloads that fail validation are not reclassified as EMPTY."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.FAILED.value
    assert job.Retries == 1
    queued = mock_queue.put.call_args.args[0]
    assert queued.items == []
    assert queued.job.Status == hidrocli.jobs.runner.JobConfig.Status.FAILED.value


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data')
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_tags_items_with_job_id(
        mock_token, mock_request, mock_queue):
    items = [{"codigoestacao": 1}]
    mock_request.return_value = (True, items)
    job = MagicMock()
    job.ID = 42
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(
        job, hidrocli.jobs.runner.JobConfig.Base.BASIN
    )

    queued = mock_queue.put.call_args.args[0]
    assert queued.items[0]["_JobID"] == 42


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', side_effect=_http_error(401))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_skips_unauthorized(mock_token, mock_request,
                                               mock_queue):
    """A 401 leaves the job PENDING and excludes it from this run."""

    config = hidrocli.jobs.runner.JobConfig.Series.RAIN
    job    = MagicMock()
    job.ID = 42
    job.Status = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    mock_queue.put.assert_not_called()


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data',
       side_effect=_http_error(417, SQL_GRAMMAR_BODY))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_marks_invalid_on_api_error(mock_token,
                                                       mock_request,
                                                       mock_queue):
    """A 417 with a SQLGrammarException body marks the job INVALID."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.INVALID.value
    assert job.Retries == 0
    mock_queue.put.assert_called_once()
    queued = mock_queue.put.call_args.args[0]
    assert queued.job.Status == hidrocli.jobs.runner.JobConfig.Status.INVALID.value
    assert queued.items == []


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data',
       side_effect=hidrocli.jobs.runner.RequestException("Connection aborted."))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_skips_on_request_error(mock_token, mock_request,
                                                   mock_queue):
    """A network error leaves the job PENDING and excludes it from this run."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0
    mock_queue.put.assert_not_called()


@patch('hidrocli.jobs.runner._throttle')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data')
@patch('hidrocli.jobs.runner.get_token', side_effect=_http_error(504))
def test_handle_job_request_throttles_on_token_server_error(
        mock_token, mock_request, mock_queue, mock_throttle):
    """A 5xx during token acquisition throttles and leaves the job PENDING."""

    config = hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0
    mock_request.assert_not_called()
    mock_queue.put.assert_not_called()
    mock_throttle.assert_called_once()


@patch('hidrocli.jobs.runner._throttle')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data',
       side_effect=ChunkedEncodingError("Response ended prematurely"))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_skips_chunked_encoding_without_throttle(
        mock_token, mock_request, mock_queue, mock_throttle):
    """A truncated response leaves the job PENDING without throttling."""

    config = hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0
    mock_queue.put.assert_not_called()
    mock_throttle.assert_not_called()


@patch('hidrocli.jobs.runner._throttle')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data',
       side_effect=ReadTimeout("read timed out"))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_skips_and_throttles_on_timeout(
        mock_token, mock_request, mock_queue, mock_throttle):
    """A timeout leaves the job PENDING, keeps retries, and throttles the pool."""

    config = hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0
    mock_queue.put.assert_not_called()
    mock_throttle.assert_called_once()


@patch('hidrocli.jobs.runner._throttle')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data',
       side_effect=ReadTimeout("read timed out"))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_counts_read_json_timeout(
        mock_token, mock_request, mock_queue, mock_throttle, monkeypatch):
    """A timed-out cache fallback increments the read-json error counter."""

    _set_config(monkeypatch, READ_JSON=True)
    hidrocli.jobs.runner._reset_request_errors()
    job = MagicMock()
    job.ID      = 42
    job.Status  = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(
        job, hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
    )

    assert hidrocli.jobs.runner._request_error_count() == 1
    assert job.Status == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', return_value=(False, []))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_counts_read_json_failed_request(
        mock_token, mock_request, mock_queue, monkeypatch):
    """A failed cache-miss API request increments the read-json error counter."""

    _set_config(monkeypatch, READ_JSON=True)
    hidrocli.jobs.runner._reset_request_errors()
    job = MagicMock()
    job.ID      = 42
    job.Status  = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(
        job, hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
    )

    assert hidrocli.jobs.runner._request_error_count() == 1


@patch('hidrocli.jobs.runner._throttle')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', side_effect=_http_error(500))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_counts_read_json_http_error(
        mock_token, mock_request, mock_queue, mock_throttle, monkeypatch):
    """Any HTTP failure from a cache fallback counts in read-json mode."""

    _set_config(monkeypatch, READ_JSON=True)
    hidrocli.jobs.runner._reset_request_errors()
    job = MagicMock()
    job.ID      = 42
    job.Status  = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(
        job, hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
    )

    assert hidrocli.jobs.runner._request_error_count() == 1


@patch('hidrocli.jobs.runner._throttle')
@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', side_effect=_http_error(504))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_skips_on_server_error(mock_token, mock_request,
                                                  mock_queue, mock_throttle):
    """A 5xx server error leaves the job PENDING and throttles the pool."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0
    mock_queue.put.assert_not_called()
    mock_throttle.assert_called_once()


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', side_effect=_http_error(400))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_marks_failed_on_unhandled_http(mock_token,
                                                           mock_request,
                                                           mock_queue):
    """A non-401/5xx/417-SQLGrammar HTTP error marks the job FAILED."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.FAILED.value
    assert job.Retries == 1
    mock_queue.put.assert_called_once()


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', side_effect=_http_error(417))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_marks_failed_on_417_without_sql(mock_token,
                                                            mock_request,
                                                            mock_queue):
    """A 417 without the SQLGrammarException body is unhandled -> FAILED."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.FAILED.value
    assert job.Retries == 1
    mock_queue.put.assert_called_once()


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', return_value=(False, []))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_marks_failed_and_increments_retries(
        mock_token, mock_request, mock_queue):
    """A failed request marks a series job FAILED and bumps its retries."""

    config = hidrocli.jobs.runner.JobConfig.Series.GRANULOMETRY
    job    = MagicMock()
    job.ID        = 42
    job.Status    = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries   = 0
    job.to_params.return_value = {}

    hidrocli.jobs.runner.handle_job_request(job, config)

    assert job.Status  == hidrocli.jobs.runner.JobConfig.Status.FAILED.value
    assert job.Retries == 1
    mock_queue.put.assert_called_once()


def test_is_sql_grammar():
    """Only the exact 417 SQLGrammarException body is recognized."""

    assert hidrocli.jobs.runner._is_sql_grammar(
        _http_error(417, SQL_GRAMMAR_BODY).response
    )
    assert not hidrocli.jobs.runner._is_sql_grammar(None)
    assert not hidrocli.jobs.runner._is_sql_grammar(_http_error(400).response)
    assert not hidrocli.jobs.runner._is_sql_grammar(
        _http_error(417, {"code": 417, "message": "some other error"}).response
    )


def test_response_detail_includes_status_and_body():
    response = MagicMock(status_code=417)
    response.json.return_value = {
        "status": "EXPECTATION_FAILED",
        "code": 417,
        "message": "upstream proxy rejected the request",
    }

    detail = hidrocli.jobs.runner._response_detail(response)

    assert "status=417" in detail
    assert "EXPECTATION_FAILED" in detail
    assert "upstream proxy rejected" in detail


def test_response_detail_falls_back_to_text():
    response = MagicMock(status_code=417)
    response.json.side_effect = ValueError("no json")
    response.text = "plain text failure"

    detail = hidrocli.jobs.runner._response_detail(response)

    assert "status=417" in detail
    assert "plain text failure" in detail


@patch('hidrocli.jobs.runner.write_queue')
@patch('hidrocli.jobs.runner.request_job_data', side_effect=_http_error(417, {
    "status": "EXPECTATION_FAILED",
    "code": 417,
    "message": "upstream proxy rejected the request",
}))
@patch('hidrocli.jobs.runner.get_token', return_value="token")
def test_handle_job_request_logs_full_unhandled_http_error(
        mock_token, mock_request, mock_queue, caplog):
    """An unhandled HTTP error logs the job context and response body."""

    job = hidrocli.jobs.runner.TelemetryJobs(
        HidroTable="Telemetria",
        StationID=81315000,
        Date=datetime(2024, 10, 28),
        Range="DIAS_30",
        Status=hidrocli.jobs.runner.JobConfig.Status.PENDING.value,
        Retries=0,
    )
    job.ID = 42

    with caplog.at_level(logging.ERROR):
        hidrocli.jobs.runner.handle_job_request(
            job, hidrocli.jobs.runner.JobConfig.Telemetry.TELEMETRY
        )

    assert "unhandled HTTP error" in caplog.text
    assert "status=417" in caplog.text
    assert "upstream proxy rejected the request" in caplog.text
    assert "station=81315000" in caplog.text
    assert "date=2024-10-28" in caplog.text
    assert job.Status == hidrocli.jobs.runner.JobConfig.Status.FAILED.value
    assert job.Retries == 1


def test_filter_cross_section_returns_empty_without_ana_id():
    items = [{"codigoestacao": 1}]

    filtered = hidrocli.jobs.runner.filter_repeated_series_items(
        hidrocli.jobs.runner.JobConfig.Series.CROSS_SECTION, items
    )

    assert filtered == []


def test_validate_cross_section_allows_missing_ana_id():
    item = {
        "Cota":               50.0,
        "Data_Hora_Medicao":  datetime(2024, 1, 1),
        "Data_Ultima_Alteracao": None,
        "Distancia":          5.0,
        "Distancia_pipf":     10.0,
        "Eixo_X_Dist_Maxima": 10.0,
        "Eixo_X_Dist_Minima": 0.0,
        "Eixo_Y_Cota_Maxima": 100.0,
        "Eixo_Y_Cota_Minima": 0.0,
        "Elm_Geom_Passo_Cota": 10.0,
        "Nivel_Consistencia": 1,
        "Num_Levantamento":   1,
        "Num_Verticais":      1,
        "Observacoes":        "",
        "Tipo_Secao":         1,
        "codigoestacao":      1,
        "verticais":          [],
    }
    job = MagicMock()
    job.ID = 1
    job.Status = hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    job.Retries = 0

    normalized = hidrocli.jobs.runner.normalize_items(
        "PerfilTransversal", [dict(item)]
    )
    valid = hidrocli.jobs.runner.validate_series_items(
        job, hidrocli.jobs.runner.JobConfig.Series.CROSS_SECTION, normalized
    )

    assert valid == normalized
    assert job.Status == hidrocli.jobs.runner.JobConfig.Status.PENDING.value
    assert job.Retries == 0


@pytest.mark.parametrize("station_ids, expected", [
    (None, [
        (1, datetime(1950, 1, 1), datetime(1960, 1, 1)),
        (1, datetime(1980, 1, 1), datetime(1990, 1, 1)),
        (2, datetime(2000, 1, 1), datetime(2001, 1, 1)),
    ]),
    ({2}, [(2, datetime(2000, 1, 1), datetime(2001, 1, 1))]),
])
@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.get_period')
def test_update_series_job_filters_stations(
        mock_period, mock_windows, station_ids, expected, monkeypatch):
    mock_period.return_value.scalars.return_value.all.return_value = [1, 2, 3]
    mock_period.return_value.all.return_value = [
        (1, datetime(1950, 1, 1), datetime(1960, 1, 1),
            datetime(1980, 1, 1), datetime(1990, 1, 1)),
        (2, datetime(2000, 1, 1), datetime(2001, 1, 1), None, None),
    ]
    _set_config(monkeypatch, BATCH_SIZE=500)

    hidrocli.jobs.runner.update_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, station_ids
    )

    mock_windows.assert_called_once()
    assert mock_windows.call_args.args[0] == \
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    assert mock_windows.call_args.args[1] == expected


@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.get_period')
def test_update_series_job_scopes_selected_stations(
        mock_period, mock_windows, monkeypatch):
    mock_period.return_value.scalars.return_value.all.return_value = [1, 2, 3]
    mock_period.return_value.all.return_value = [
        (2, datetime(2000, 1, 1), datetime(2001, 1, 1), None, None),
    ]
    _set_config(monkeypatch, STATIONS=[2, 4])

    hidrocli.jobs.runner.update_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    assert mock_windows.call_args.args[1] == [
        (2, datetime(2000, 1, 1), datetime(2001, 1, 1)),
    ]


@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.get_period')
def test_update_series_job_skips_without_stations(
        mock_period, mock_windows, monkeypatch):
    _set_config(monkeypatch, STATIONS=[])

    hidrocli.jobs.runner.update_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, set()
    )

    mock_period.assert_not_called()
    mock_windows.assert_not_called()


@pytest.mark.parametrize("start, end", [
    (datetime(1911, 5, 1),  datetime(2026, 11, 26)),
    (datetime(2024, 2, 29), datetime(2030, 1, 1)),
    (datetime(2026, 11, 26), datetime(2026, 11, 26)),
    (datetime(2019, 6, 1),  datetime(2100, 1, 1)),
])
def test_process_period_never_exceeds_one_year(monkeypatch, start, end):
    """Every generated window stays within the ANA 366-day limit."""

    import hidrocli.jobs.runner as runner

    monkeypatch.setattr(runner, "_yesterday", lambda: datetime(2026, 11, 27))
    jobs = runner.process_period(1, start, end, runner.JobConfig.Series.RAIN)

    assert jobs
    assert all(
        (job.ToDate - job.FromDate).days <= 366
        for job in jobs
    )
    for previous, current in zip(jobs, jobs[1:]):
        assert previous.ToDate + timedelta(days=1) == current.FromDate
    assert jobs[0].FromDate == start
    assert jobs[-1].ToDate == min(end, datetime(2026, 11, 27))





def test_check_series_job_plans_both_rain_periods(monkeypatch):
    """A missing station with two disjoint rain periods gets two job ranges."""

    import hidrocli.jobs.runner as runner

    rows = [(
        1,
        datetime(1950, 1, 1), datetime(1960, 1, 1),
        datetime(1980, 1, 1), datetime(1990, 1, 1),
    )]

    with patch.object(runner, "get_period") as get_period, \
         patch.object(runner, "get_station_ids", return_value=set()), \
         patch.object(runner, "create_series_jobs") as create_jobs, \
         patch.object(runner, "update_series_job"), \
         patch.object(runner, "trigger_jobs"):
        get_period.return_value.all.return_value = rows
        _set_config(monkeypatch, STATIONS=[])
        runner.check_series_job(runner.JobConfig.Series.RAIN)

    assert create_jobs.call_args.args[0] == [
        (1, datetime(1950, 1, 1), datetime(1960, 1, 1)),
        (1, datetime(1980, 1, 1), datetime(1990, 1, 1)),
    ]


def test_check_series_job_merges_overlapping_rain_periods(monkeypatch):
    """Overlapping rain periods produce one merged job range."""

    import hidrocli.jobs.runner as runner

    rows = [(
        1,
        datetime(2000, 1, 1), datetime(2010, 1, 1),
        datetime(2005, 1, 1), datetime(2015, 1, 1),
    )]

    with patch.object(runner, "get_period") as get_period, \
         patch.object(runner, "get_station_ids", return_value=set()), \
         patch.object(runner, "create_series_jobs") as create_jobs, \
         patch.object(runner, "update_series_job"), \
         patch.object(runner, "trigger_jobs"):
        get_period.return_value.all.return_value = rows
        _set_config(monkeypatch, STATIONS=[])
        runner.check_series_job(runner.JobConfig.Series.RAIN)

    assert create_jobs.call_args.args[0] == [
        (1, datetime(2000, 1, 1), datetime(2015, 1, 1)),
    ]


def test_check_series_job_uses_valid_alternate_period(monkeypatch):
    """A reversed current period does not hide a valid alternate period."""

    import hidrocli.jobs.runner as runner

    rows = [(
        1,
        datetime(2020, 1, 1), datetime(2019, 1, 1),
        datetime(1980, 1, 1), datetime(1990, 1, 1),
    )]

    with patch.object(runner, "get_period") as get_period, \
         patch.object(runner, "get_station_ids", return_value=set()), \
         patch.object(runner, "create_series_jobs") as create_jobs, \
         patch.object(runner, "update_series_job"), \
         patch.object(runner, "trigger_jobs"):
        get_period.return_value.all.return_value = rows
        _set_config(monkeypatch, STATIONS=[])
        runner.check_series_job(runner.JobConfig.Series.RAIN)

    assert create_jobs.call_args.args[0] == [
        (1, datetime(1980, 1, 1), datetime(1990, 1, 1)),
    ]


def test_check_series_job_creates_no_jobs_for_invalid_periods(monkeypatch):
    """Two invalid periods create no row and no job creation call."""

    import hidrocli.jobs.runner as runner

    rows = [(
        1,
        datetime(2020, 1, 1), datetime(2019, 1, 1),
        datetime(2010, 1, 1), datetime(2009, 1, 1),
    )]

    with patch.object(runner, "get_period") as get_period, \
         patch.object(runner, "get_station_ids", return_value=set()), \
         patch.object(runner, "create_series_jobs") as create_jobs, \
         patch.object(runner, "update_series_job"), \
         patch.object(runner, "trigger_jobs"):
        get_period.return_value.all.return_value = rows
        _set_config(monkeypatch, STATIONS=[])
        runner.check_series_job(runner.JobConfig.Series.RAIN)

    create_jobs.assert_not_called()


def test_update_series_job_windows_groups_multiple_intervals(monkeypatch):
    """Two intervals for one station become one combined desired list."""

    import hidrocli.jobs.runner as runner

    _set_config(monkeypatch, BATCH_SIZE=100)
    with patch.object(runner, "get_job_windows", return_value=set()), \
         patch.object(runner, "get_jobs_by_station", return_value={}), \
         patch.object(runner, "update_job_mappings") as update_jobs, \
         patch.object(runner, "insert_jobs_bulk") as insert_jobs:
        runner.update_series_job_windows(
            runner.JobConfig.Series.RAIN,
            [
                (10, datetime(2020, 1, 1), datetime(2021, 1, 1)),
                (10, datetime(2025, 1, 1), datetime(2026, 1, 1)),
            ],
        )

    update_jobs.assert_not_called()
    inserted = insert_jobs.call_args.args[0]
    assert [(job.FromDate, job.ToDate) for job in inserted] == [
        (datetime(2020, 1, 1), datetime(2021, 1, 1)),
        (datetime(2025, 1, 1), datetime(2026, 1, 1)),
    ]


@patch('hidrocli.jobs.runner.update_series_job')
@patch('hidrocli.jobs.runner.count_job', return_value=0)
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.create_series_jobs')
@patch('hidrocli.jobs.runner.get_station_ids')
@patch('hidrocli.jobs.runner.get_period')
@pytest.mark.parametrize("stations", [
    [1, 2, 3],
    [],
])
def test_check_series_job_creates_only_missing_stations(
        mock_period, mock_station_ids, mock_create, mock_trigger,
        mock_count, mock_update, monkeypatch, stations):
    mock_period.return_value.all.return_value = [
        _rain_period_row(1, datetime(2000, 1, 1), datetime(2010, 1, 1)),
        _rain_period_row(2, datetime(2000, 1, 1), datetime(2010, 1, 1)),
        _rain_period_row(3, datetime(2000, 1, 1), datetime(2010, 1, 1)),
    ]
    mock_station_ids.return_value = {1, 3}
    _set_config(monkeypatch, STATIONS=stations)

    hidrocli.jobs.runner.check_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    mock_create.assert_called_once()
    assert [row[0] for row in mock_create.call_args.args[0]] == [2]
    mock_station_ids.assert_any_call(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, stations
    )
    mock_update.assert_called_once()
    mock_trigger.assert_not_called()


@patch('hidrocli.jobs.runner.update_series_job')
@patch('hidrocli.jobs.runner.count_job', return_value=0)
@patch('hidrocli.jobs.runner.create_series_jobs')
@patch('hidrocli.jobs.runner.get_station_ids', return_value={1})
@patch('hidrocli.jobs.runner.get_period')
def test_check_series_job_warns_for_unknown_station(
        mock_period, mock_station_ids, mock_create, mock_count,
        mock_update, monkeypatch, caplog):
    mock_period.return_value.all.return_value = [
        _rain_period_row(1, datetime(2000, 1, 1), datetime(2010, 1, 1))
    ]
    _set_config(monkeypatch, STATIONS=[1, 99])

    hidrocli.jobs.runner.check_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    mock_create.assert_not_called()
    assert "99" in caplog.text


@patch('hidrocli.jobs.runner.reset_jobs', return_value=1)
def test_prepare_job_resets_series_with_run_scope(mock_reset, monkeypatch):
    initial = datetime(2020, 1, 1)
    final   = datetime(2021, 1, 1)
    _set_config(
        monkeypatch, RETRY_INVALID=True, RESET_RETRIES=True,
        STATIONS=[7], INITIAL_DATE=initial, FINAL_DATE=final,
    )

    hidrocli.jobs.runner._prepare_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    invalid, retries = mock_reset.call_args_list
    assert invalid.args == (
        hidrocli.jobs.runner.JobConfig.Series.RAIN,
        {
            "Status":  hidrocli.jobs.runner.JobConfig.Status.PENDING.value,
            "Retries": 0,
        },
        [hidrocli.jobs.runner.JobConfig.Status.INVALID.value],
    )
    assert invalid.kwargs == {
        "stations": [7], "initial_date": initial, "final_date": final,
    }
    assert retries.args == (
        hidrocli.jobs.runner.JobConfig.Series.RAIN, {"Retries": 0},
    )
    assert retries.kwargs == {
        "stations": [7], "initial_date": initial, "final_date": final,
    }


@patch('hidrocli.jobs.runner.reset_jobs', return_value=0)
def test_prepare_job_omits_series_scope_for_base(mock_reset, monkeypatch):
    _set_config(
        monkeypatch, RETRY_INVALID=True, RESET_RETRIES=True,
        STATIONS=[7], INITIAL_DATE=datetime(2020, 1, 1),
    )

    hidrocli.jobs.runner._prepare_job(
        hidrocli.jobs.runner.JobConfig.Base.BASIN
    )

    invalid, retries = mock_reset.call_args_list
    assert invalid.args == (
        hidrocli.jobs.runner.JobConfig.Base.BASIN,
        {
            "Status":  hidrocli.jobs.runner.JobConfig.Status.PENDING.value,
            "Retries": 0,
        },
        [hidrocli.jobs.runner.JobConfig.Status.INVALID.value],
    )
    assert invalid.kwargs == {}
    assert retries.args == (
        hidrocli.jobs.runner.JobConfig.Base.BASIN, {"Retries": 0},
    )
    assert retries.kwargs == {}


@patch('hidrocli.jobs.runner.reset_jobs')
def test_prepare_job_skips_resets_without_flags(mock_reset, monkeypatch):
    _set_config(monkeypatch, RETRY_INVALID=False, RESET_RETRIES=False)

    hidrocli.jobs.runner._prepare_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    mock_reset.assert_not_called()


def test_run_prepares_each_base_job_before_checking(monkeypatch):
    """Queue resets happen once before recursion into the base-job checks."""

    import hidrocli.jobs.runner as runner

    calls = []
    monkeypatch.setattr(runner, "_announce", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "_print_job_header", lambda job: None)
    monkeypatch.setattr(
        runner, "_prepare_job",
        lambda job: calls.append(("prepare", job)),
    )
    monkeypatch.setattr(
        runner, "check_base_job",
        lambda job: calls.append(("check", job)),
    )
    monkeypatch.setattr(runner, "CONFIG", runner.CONFIG)

    runner.run(runner.CONFIG._replace(
        SKIP=tuple(runner.JobConfig.Series) + tuple(runner.JobConfig.Telemetry)
    ))

    expected = []
    for job in runner.JobConfig.Base:
        expected.extend([("prepare", job), ("check", job)])
    assert calls == expected


@patch('hidrocli.jobs.runner.create_job_filters', return_value=[])
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.count_job', side_effect=[2, 0])
def test_trigger_jobs_retries_until_none(mock_count, mock_trigger,
                                         mock_filters):
    hidrocli.jobs.runner.trigger_jobs(
        hidrocli.jobs.runner.JobConfig.Series.RAIN,
        hidrocli.jobs.runner.SERIES_RETRY_DEPTH,
    )

    assert mock_count.call_count == 2
    mock_trigger.assert_called_once_with(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, [], 2,
        read_json=None, label="Request",
    )
    assert mock_filters.call_args.args[1] == [
        hidrocli.jobs.runner.JobConfig.Status.FAILED.value,
        hidrocli.jobs.runner.JobConfig.Status.PENDING.value,
    ]
    assert mock_filters.call_args.kwargs["max_retries"] is True


@patch('hidrocli.jobs.runner.create_job_filters', return_value=[])
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.count_job', return_value=1)
def test_trigger_jobs_stops_at_retry_depth(mock_count, mock_trigger,
                                           mock_filters, caplog):
    """Persistent pending jobs stop after the configured same-run retries."""

    with caplog.at_level(logging.WARNING):
        hidrocli.jobs.runner.trigger_jobs(
            hidrocli.jobs.runner.JobConfig.Series.RAIN,
            hidrocli.jobs.runner.SERIES_RETRY_DEPTH,
        )

    assert mock_trigger.call_count == 1 + hidrocli.jobs.runner.SERIES_RETRY_DEPTH
    assert "remain pending/failed after" in caplog.text


def test_request_filter_uses_read_date_for_old_windows(monkeypatch):
    import hidrocli.jobs.runner as runner

    _set_config(monkeypatch, FILTER="DATA_ULTIMA_ATUALIZACAO")
    now = datetime.now()

    old_rain = runner.SeriesJobs(
        HidroTable="Chuvas",
        StationID=1,
        FromDate=now - timedelta(days=400),
        ToDate=now - timedelta(days=300),
        Status=1,
    )
    recent_rain = runner.SeriesJobs(
        HidroTable="Chuvas",
        StationID=1,
        FromDate=now - timedelta(days=30),
        ToDate=now,
        Status=1,
    )
    old_telemetry = runner.TelemetryJobs(
        HidroTable="Telemetria",
        StationID=1,
        Date=now - timedelta(days=400),
        Range="DIAS_30",
        Status=1,
    )
    base_job = MagicMock()

    assert runner._request_filter(old_rain) == "DATA_LEITURA"
    assert runner._request_filter(recent_rain) == "DATA_ULTIMA_ATUALIZACAO"
    assert runner._request_filter(old_telemetry) == "DATA_LEITURA"
    assert runner._request_filter(base_job) == "DATA_ULTIMA_ATUALIZACAO"


def test_process_period_caps_future_end():
    future = datetime.now() + timedelta(days=365)
    jobs = hidrocli.jobs.runner.process_period(
        1,
        datetime(2024, 1, 1),
        future,
        hidrocli.jobs.runner.JobConfig.Series.RAIN,
    )

    assert jobs
    assert all(job.ToDate <= datetime.now() for job in jobs)
    assert jobs[-1].ToDate < future


def test_process_period_creates_yearly_windows():
    jobs = hidrocli.jobs.runner.process_period(
        1,
        datetime(2020, 6, 1),
        datetime(2022, 1, 1),
        hidrocli.jobs.runner.JobConfig.Series.RAIN,
    )

    assert [(job.FromDate, job.ToDate) for job in jobs] == [
        (datetime(2020, 6, 1), datetime(2021, 5, 31)),
        (datetime(2021, 6, 1), datetime(2022, 1, 1)),
    ]


def _series_job(job_id, station, start, end, status=5, retries=0):
    job = hidrocli.jobs.runner.SeriesJobs(
        HidroTable=hidrocli.jobs.runner.JobConfig.Series.RAIN,
        StationID=station,
        FromDate=start,
        ToDate=end,
        Status=status,
        Retries=retries,
    )
    job.ID = job_id
    return job


def test_reconcile_jobs_keeps_updates_and_inserts():
    exact   = _series_job(1, 10, datetime(2020, 1, 1), datetime(2021, 1, 1))
    overlap = _series_job(2, 10, datetime(2020, 6, 1), datetime(2021, 6, 1))
    jobs    = [exact, overlap]
    desired = [
        _series_job(None, 10, datetime(2020, 1, 1), datetime(2021, 1, 1), status=1),
        _series_job(None, 10, datetime(2021, 1, 1), datetime(2022, 1, 1), status=1),
        _series_job(None, 10, datetime(2022, 1, 1), datetime(2023, 1, 1), status=1),
    ]

    updates, new_jobs = hidrocli.jobs.runner._reconcile_jobs(jobs, desired)

    assert updates == [{
        "ID":       overlap.ID,
        "FromDate": desired[1].FromDate,
        "ToDate":   desired[1].ToDate,
        "Status":   desired[1].Status,
        "Retries":  0,
    }]
    assert new_jobs == [desired[2]]
    assert jobs == []


def test_update_series_job_windows_keeps_exact_matches(monkeypatch):
    import hidrocli.jobs.runner as runner

    start, end = datetime(2020, 1, 1), datetime(2021, 1, 1)
    _set_config(monkeypatch, BATCH_SIZE=100)

    with patch.object(
        runner, "get_job_windows", return_value={(10, start, end)}
    ), patch.object(runner, "get_jobs_by_station") as get_jobs, \
         patch.object(runner, "update_job_mappings") as update_jobs, \
         patch.object(runner, "insert_jobs_bulk") as insert_jobs:
        runner.update_series_job_windows(
            runner.JobConfig.Series.RAIN, [(10, start, end)]
        )

    get_jobs.assert_not_called()
    update_jobs.assert_not_called()
    insert_jobs.assert_not_called()


def test_update_series_job_windows_updates_overlapping_job(monkeypatch):
    import hidrocli.jobs.runner as runner

    old_start, old_end = datetime(2020, 1, 1), datetime(2021, 1, 1)
    job = _series_job(7, 10, old_start, old_end, status=5, retries=3)
    _set_config(monkeypatch, BATCH_SIZE=100)
    start, end = datetime(2020, 6, 1), datetime(2021, 6, 1)

    with patch.object(
        runner, "get_job_windows", return_value={(10, old_start, old_end)}
    ), patch.object(runner, "get_jobs_by_station", return_value={10: [job]}), \
         patch.object(runner, "update_job_mappings") as update_jobs, \
         patch.object(runner, "insert_jobs_bulk") as insert_jobs:
        runner.update_series_job_windows(
            runner.JobConfig.Series.RAIN, [(10, start, end)]
        )

    update_jobs.assert_called_once()
    mapping = update_jobs.call_args.args[1][0]
    assert mapping == {
        "ID":       job.ID,
        "FromDate": start,
        "ToDate":   end,
        "Status":   hidrocli.jobs.runner.JobConfig.Status.PENDING.value,
        "Retries":  0,
    }
    insert_jobs.assert_not_called()


def test_update_series_job_windows_inserts_missing_year(monkeypatch):
    import hidrocli.jobs.runner as runner

    _set_config(monkeypatch, BATCH_SIZE=100)
    start, end = datetime(2020, 1, 1), datetime(2021, 1, 1)

    with patch.object(runner, "get_job_windows", return_value=set()), \
         patch.object(runner, "get_jobs_by_station", return_value={}), \
         patch.object(runner, "update_job_mappings") as update_jobs, \
         patch.object(runner, "insert_jobs_bulk") as insert_jobs:
        runner.update_series_job_windows(
            runner.JobConfig.Series.RAIN, [(10, start, end)]
        )

    update_jobs.assert_not_called()
    insert_jobs.assert_called_once()
    inserted = insert_jobs.call_args.args[0][0]
    assert inserted.StationID == 10
    assert inserted.FromDate == start
    assert inserted.ToDate == end
    assert inserted.Status == hidrocli.jobs.runner.JobConfig.Status.PENDING.value


@patch('hidrocli.jobs.runner.trigger_jobs')
@patch('hidrocli.jobs.runner.update_series_job')
@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.create_series_jobs')
@patch('hidrocli.jobs.runner.get_station_ids', return_value={2})
@patch('hidrocli.jobs.runner.get_period')
def test_check_series_job_applies_date_overrides(
        mock_period, mock_station_ids, mock_create, mock_update_windows,
        mock_update, mock_trigger, monkeypatch):
    mock_period.return_value.all.return_value = [
        _rain_period_row(1, datetime(2000, 1, 1), datetime(2010, 1, 1)),
        _rain_period_row(2, datetime(2001, 1, 1), datetime(2011, 1, 1)),
    ]
    _set_config(
        monkeypatch,
        STATIONS=[], INITIAL_DATE=datetime(2005, 1, 1),
        FINAL_DATE=datetime(2008, 1, 1),
    )

    hidrocli.jobs.runner.check_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    mock_create.assert_called_once()
    created = mock_create.call_args.args[0]
    assert created == [(1, datetime(2005, 1, 1), datetime(2008, 1, 1))]
    mock_update_windows.assert_called_once()
    assert mock_update_windows.call_args.args == (
        hidrocli.jobs.runner.JobConfig.Series.RAIN,
        [(2, datetime(2005, 1, 1), datetime(2008, 1, 1))],
    )
    assert mock_update_windows.call_args.kwargs["stats"] == {
        "created": 0, "updated": 0,
    }
    mock_update.assert_not_called()
    mock_trigger.assert_called_once()


@patch('hidrocli.jobs.runner.trigger_jobs')
@patch('hidrocli.jobs.runner.update_series_job')
@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.create_series_jobs')
@patch('hidrocli.jobs.runner.get_station_ids', return_value=set())
@patch('hidrocli.jobs.runner.get_period')
def test_check_series_job_keeps_stale_reset_without_final_date(
        mock_period, mock_station_ids, mock_create, mock_update_windows,
        mock_update, mock_trigger, monkeypatch):
    mock_period.return_value.all.return_value = [
        _rain_period_row(1, datetime(2000, 1, 1), datetime(2010, 1, 1)),
    ]
    _set_config(
        monkeypatch,
        STATIONS=[], INITIAL_DATE=datetime(2005, 1, 1), FINAL_DATE=None,
    )

    hidrocli.jobs.runner.check_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    mock_update.assert_called_once_with(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, set()
    )


@patch('hidrocli.jobs.runner.trigger_jobs')
@patch('hidrocli.jobs.runner.update_series_job')
@patch('hidrocli.jobs.runner.update_series_job_windows')
@patch('hidrocli.jobs.runner.create_series_jobs')
@patch('hidrocli.jobs.runner.get_station_ids', return_value={2})
@patch('hidrocli.jobs.runner.get_period')
def test_check_series_job_reconciles_only_existing_stations(
        mock_period, mock_station_ids, mock_create, mock_update_windows,
        mock_update, mock_trigger, monkeypatch):
    mock_period.return_value.all.return_value = [
        _rain_period_row(1, datetime(2000, 1, 1), datetime(2010, 1, 1)),
        _rain_period_row(2, datetime(2001, 1, 1), datetime(2011, 1, 1)),
    ]
    _set_config(monkeypatch, STATIONS=[], FINAL_DATE=None)

    hidrocli.jobs.runner.check_series_job(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    mock_create.assert_called_once()
    assert [row[0] for row in mock_create.call_args.args[0]] == [1]
    mock_update.assert_called_once_with(
        hidrocli.jobs.runner.JobConfig.Series.RAIN, {2}
    )


@patch('hidrocli.jobs.runner.create_job_filters', return_value=[])
@patch('hidrocli.jobs.runner.trigger_job')
@patch('hidrocli.jobs.runner.count_job', return_value=0)
def test_trigger_jobs_passes_date_bounds(
        mock_count, mock_trigger, mock_filters, monkeypatch):
    initial = datetime(2020, 1, 1)
    final   = datetime(2021, 1, 1)
    _set_config(monkeypatch, INITIAL_DATE=initial, FINAL_DATE=final)

    hidrocli.jobs.runner.trigger_jobs(
        hidrocli.jobs.runner.JobConfig.Series.RAIN
    )

    assert mock_filters.call_args.kwargs["initial_date"] == initial
    assert mock_filters.call_args.kwargs["final_date"] == final
