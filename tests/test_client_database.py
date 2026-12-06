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
from unittest.mock import patch

from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError

from hidrocli.config import setup_logger
from hidrocli.database        import *
from hidrocli.database.client import *

setup_logger()

@pytest.fixture
def client_db(tmp_path):
    """Create a temporary CLIENT database for testing."""

    db_path = str(tmp_path / "client.db")
    db_type = DatabaseType.CLIENT
    from hidrocli.database import _setup_db
    connection = _setup_db(db_path, db_type)
    with patch('hidrocli.database.client.CLIENT_DB', connection):
        yield connection
        ClientBase.metadata.drop_all(connection.engine)
        connection.close()


def test_insert_credentials_creates_entry(client_db):
    """TODO."""

    insert_credentials(user_id="test_user", password="test_pass")
    session = client_db.get_session()
    result = session.query(Credentials).filter_by(ID="test_user").first()
    assert result is not None
    assert result.ID == "test_user"
    assert result.Password == "test_pass"
    session.close()


def test_check_credetials(client_db):
    check_result = check_credentials()
    assert check_result == 0
    insert_credentials(user_id="test_user", password="test_pass")
    check_result = check_credentials()
    assert check_result == 1


def test_get_credentials(client_db):

    credentials = get_credentials()
    assert credentials == None

    insert_credentials(user_id="test_user", password="test_pass")
    credentials = get_credentials()
    assert credentials is not None
    assert credentials.ID == "test_user"
    assert credentials.Password == "test_pass"


def test_add_token(client_db):
    insert_credentials(user_id="test_user", password="test_pass")
    credential = get_credentials()
    from datetime import datetime, timedelta;
    expires = datetime.now() - timedelta(days=1)
    add_token(credential.RegistroID, "test_token", expires)
    session = client_db.get_session()
    result = session.query(Token).filter_by(CredentialID=credential.RegistroID).first()
    assert result is not None
    assert result.Token == "test_token"
    assert result.Expires is not None
    assert isinstance(result.Expires, datetime)
    session.close()


def test_get_token(client_db):
    insert_credentials(user_id="test_user", password="test_pass")
    credential = get_credentials()
    from datetime import datetime, timedelta;
    expires = datetime.now() - timedelta(days=1)
    add_token(credential.RegistroID, "test_token", expires)
    result = get_token_model()
    assert result is not None
    assert result.Token == "test_token"
    assert result.Expires is not None
    assert isinstance(result.Expires, datetime)


def test_update_token(client_db):
    insert_credentials(user_id="test_user", password="test_pass")
    credential = get_credentials()
    from datetime import datetime, timedelta
    expires = datetime.now() - timedelta(days=1)
    add_token(credential.RegistroID, "test_token", expires)
    token = get_token_model()
    update_token(token.RegistroID, "new_token", datetime.now())
    result = get_token_model()
    assert result is not None
    assert result.Token == "new_token"
    assert result.Expires is not None
    assert isinstance(result.Expires, datetime)
    assert result.Expires != token.Expires


@pytest.mark.parametrize("table_name, expected_result", [
    ("Bacia",     BaseJobs), ("SubBacia",  BaseJobs),
    ("Entidade",  BaseJobs), ("Municipio", BaseJobs),
    ("Rio",       BaseJobs), ("Estado",    BaseJobs)
])
def test_get_job_model(client_db, table_name, expected_result):
    model = get_job_model(table_name)
    assert model == expected_result


@pytest.fixture
def base_jobs():
    return [
        BaseJobs(HidroTable="Bacia",     Status=1),
        BaseJobs(HidroTable="SubBacia",  Status=1),
        BaseJobs(HidroTable="Entidade",  Status=1),
        BaseJobs(HidroTable="Municipio", Status=1),
        BaseJobs(HidroTable="Rio",       Status=1),
        BaseJobs(HidroTable="Estado",    Status=1),
    ]


@pytest.mark.parametrize("job_type, jobs", [
    (BaseJobs, "base_jobs"),
])
def test_insert_jobs(client_db, job_type, jobs, request):

    jobs = request.getfixturevalue(jobs)
    insert_jobs(jobs)
    session = client_db.get_session()
    inserted_jobs = session.query(job_type).all()
    assert len(inserted_jobs) == len(jobs)
    session.close()


@pytest.mark.parametrize("job", [pytest.param("base_jobs", marks=[])])
def test_update_base_jobs(client_db, job, request):

    jobs = request.getfixturevalue(job)
    session = client_db.get_session()
    session.add_all(jobs)
    session.commit()
    inserted_jobs = session.query(BaseJobs).all()
    assert len(inserted_jobs) == len(jobs)
    session.close()

    import random;
    from datetime import datetime;
    for job in jobs:
        job.Status = random.randint(2, 5)
        job.LastCheck = datetime.now()
    update_jobs(jobs, job.HidroTable)
    session = client_db.get_session()
    updated_jobs = session.query(BaseJobs).all()
    for updated_job in updated_jobs:
        assert 2 <= updated_job.Status <= 5
        assert updated_job.LastCheck is not None
        assert isinstance(job.LastCheck, datetime)
    session.close()


BASE_JOB_FILTERS = [
    ("Bacia",     None, False), ("SubBacia",  [],   False),
    ("Entidade",  [1],  False), ("Municipio", None, True),
    ("Rio",       [],   True),  ("Estado",    [1],  True),
]

@pytest.mark.parametrize("job_name, status, last_check", BASE_JOB_FILTERS)
def test_create_job_filters(client_db, job_name, status, last_check):
    model = get_job_model(job_name)
    result = create_job_filters(job_name, status, last_check)
    result_len = 1

    assert str(result[0]) == str(model.HidroTable == job_name)

    if status and not last_check:
        result_len += 1
        expected_status_filter = model.Status.in_(status)
        assert str(result[1]) == str(expected_status_filter)

    if last_check and not status:
        result_len += 1
        from datetime import datetime
        assert str(result[1]) == str(model.LastCheck < datetime.today())

    if last_check and status:
        result_len += 1
        from sqlalchemy import or_
        from datetime import datetime
        expected = or_(model.Status.in_(status), model.LastCheck < datetime.today())
        assert str(result[1]) == str(expected)

    assert len(result) == (result_len)


def test_create_job_filters_scopes_selected_stations(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas",
            StationID=station,
            FromDate=datetime(2020, 1, 1),
            ToDate=datetime(2021, 1, 1),
            Status=1,
        )
        for station in (7, 9)
    ])

    filters = create_job_filters("Chuvas", [1], False, stations=[7])

    assert count_job("Chuvas", filters) == 1


def test_reset_invalid_jobs_requeues_and_clears_retries(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2021, 1, 1),
            Status=JobStatus.INVALID.value, Retries=2,
        ),
        SeriesJobs(
            HidroTable="Chuvas", StationID=2,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2021, 1, 1),
            Status=JobStatus.INVALID.value, Retries=0,
        ),
        SeriesJobs(
            HidroTable="Chuvas", StationID=3,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2021, 1, 1),
            Status=JobStatus.PENDING.value, Retries=2,
        ),
    ])

    assert reset_jobs(
        "Chuvas",
        {"Status": JobStatus.PENDING.value, "Retries": 0},
        [JobStatus.INVALID.value],
    ) == 2

    session = client_db.get_session()
    try:
        jobs = {
            job.StationID: job for job in session.query(SeriesJobs).all()
        }
    finally:
        session.close()

    assert jobs[1].Status  == JobStatus.PENDING.value
    assert jobs[1].Retries == 0
    assert jobs[2].Status  == JobStatus.PENDING.value
    assert jobs[2].Retries == 0
    assert jobs[3].Status  == JobStatus.PENDING.value
    assert jobs[3].Retries == 2


def test_reset_invalid_jobs_honors_run_filters(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=station,
            FromDate=start, ToDate=start + timedelta(days=365),
            Status=JobStatus.INVALID.value,
        )
        for station, start in [
            (1, datetime(2020, 1, 1)),
            (1, datetime(2022, 1, 1)),
            (2, datetime(2020, 1, 1)),
        ]
    ])

    changed = reset_jobs(
        "Chuvas",
        {"Status": JobStatus.PENDING.value, "Retries": 0},
        [JobStatus.INVALID.value],
        stations=[1],
        initial_date=datetime(2019, 1, 1),
        final_date=datetime(2021, 1, 1),
    )

    session = client_db.get_session()
    try:
        statuses = {
            (job.StationID, job.FromDate): job.Status
            for job in session.query(SeriesJobs).all()
        }
    finally:
        session.close()

    assert changed == 1
    assert statuses[(1, datetime(2020, 1, 1))] == JobStatus.PENDING.value
    assert statuses[(1, datetime(2022, 1, 1))] == JobStatus.INVALID.value
    assert statuses[(2, datetime(2020, 1, 1))] == JobStatus.INVALID.value


def test_reset_invalid_jobs_uses_telemetry_date_column(client_db):
    insert_jobs([
        TelemetryJobs(
            HidroTable="Telemetria", StationID=1, Date=job_date,
            Range="DIAS_30", Status=JobStatus.INVALID.value, Retries=2,
        )
        for job_date in (datetime(2020, 1, 1), datetime(2021, 1, 1))
    ])

    changed = reset_jobs(
        "Telemetria",
        {"Status": JobStatus.PENDING.value, "Retries": 0},
        [JobStatus.INVALID.value],
        stations=[1],
        initial_date=datetime(2019, 1, 1),
        final_date=datetime(2020, 12, 31),
    )

    session = client_db.get_session()
    try:
        jobs = {
            job.Date: job for job in session.query(TelemetryJobs).all()
        }
    finally:
        session.close()

    assert changed == 1
    assert jobs[datetime(2020, 1, 1)].Status  == JobStatus.PENDING.value
    assert jobs[datetime(2020, 1, 1)].Retries == 0
    assert jobs[datetime(2021, 1, 1)].Status  == JobStatus.INVALID.value
    assert jobs[datetime(2021, 1, 1)].Retries == 2


def test_reset_job_retries_clears_only_selected_jobs(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=station,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2021, 1, 1),
            Status=JobStatus.FAILED.value, Retries=retries,
        )
        for station, retries in [(1, 3), (2, 2), (3, 0)]
    ])

    changed = reset_jobs("Chuvas", {"Retries": 0}, stations=[1, 3])

    session = client_db.get_session()
    try:
        retries = {
            job.StationID: job.Retries
            for job in session.query(SeriesJobs).all()
        }
    finally:
        session.close()

    assert changed == 1
    assert retries == {1: 0, 2: 2, 3: 0}


def test_reset_job_retries_ignores_jobs_without_counter(client_db):
    insert_jobs([BaseJobs(HidroTable="Bacia", Status=JobStatus.FAILED.value)])

    assert reset_jobs("Bacia", {"Retries": 0}) == 0


@pytest.mark.parametrize("job_type, jobs", [
    (BaseJobs, [
        BaseJobs(HidroTable="Bacia",     Status=JobStatus.PENDING.value),
        BaseJobs(HidroTable="SubBacia",  Status=JobStatus.FAILED.value),
        BaseJobs(HidroTable="Entidade",  Status=JobStatus.INVALID.value),
        BaseJobs(HidroTable="Municipio", Status=JobStatus.COMPLETED.value),
        BaseJobs(HidroTable="Rio",       Status=JobStatus.EMPTY.value),
    ]),
])
def test_count_jobs_by_status(client_db, job_type, jobs, request):
    hidro_tables = []
    for job in jobs:
        hidro_tables.append(job.HidroTable)
    insert_jobs(jobs)
    for index, table in enumerate(hidro_tables):
        result = count_job_by_status(table)
        assert result == [(index+1, 1)]


@pytest.mark.parametrize("job_type, jobs", [
    (BaseJobs, "base_jobs"),
])
def test_count_job(client_db, job_type, jobs, request):
    jobs = request.getfixturevalue(jobs)
    insert_jobs(jobs)
    for job_name, status, last_check in BASE_JOB_FILTERS:
        filters = create_job_filters(job_name, status, last_check)
        result = count_job(job_name, filters)
        if status and status[0] == 1:
            assert result == 1


def test_iter_jobs_streams_bounded_pages(client_db):
    insert_jobs([
        BaseJobs(HidroTable="Bacia", Status=1)
        for _ in range(25)
    ])

    pages   = []
    current = []
    for job in iter_jobs("Bacia", [BaseJobs.HidroTable == "Bacia"],
                         chunk_size=10):
        assert job.ID is not None
        current.append(job)
        if len(current) == 10:
            pages.append(current)
            current = []
    if current:
        pages.append(current)

    assert [len(page) for page in pages] == [10, 10, 5]


def test_iter_jobs_recent_first_orders_series_by_from_date(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas",
            StationID=station,
            FromDate=start,
            ToDate=start + timedelta(days=365),
            Status=1,
        )
        for station, start in enumerate(
            [datetime(2020, 1, 1), datetime(2022, 1, 1),
             datetime(2021, 1, 1), datetime(2021, 1, 1)],
            start=1,
        )
    ])

    jobs = list(iter_jobs(
        "Chuvas",
        [SeriesJobs.HidroTable == "Chuvas"],
        chunk_size=2,
        recent_first=True,
    ))

    assert [(job.FromDate, job.ID) for job in jobs] == sorted(
        [(job.FromDate, job.ID) for job in jobs],
        reverse=True,
    )


def test_iter_jobs_recent_first_orders_telemetry_by_date(client_db):
    insert_jobs([
        TelemetryJobs(
            HidroTable="Telemetria",
            StationID=station,
            Date=job_date,
            Range="DIAS_30",
            Status=1,
        )
        for station, job_date in enumerate(
            [datetime(2020, 1, 1), datetime(2022, 1, 1),
             datetime(2021, 1, 1), datetime(2021, 1, 1)],
            start=1,
        )
    ])

    jobs = list(iter_jobs(
        "Telemetria",
        [TelemetryJobs.HidroTable == "Telemetria"],
        chunk_size=2,
        recent_first=True,
    ))

    assert [(job.Date, job.ID) for job in jobs] == sorted(
        [(job.Date, job.ID) for job in jobs],
        reverse=True,
    )


def test_iter_jobs_recent_first_keeps_base_in_id_order(client_db):
    insert_jobs([
        BaseJobs(HidroTable="Bacia", Status=1)
        for _ in range(3)
    ])

    jobs = list(iter_jobs(
        "Bacia",
        [BaseJobs.HidroTable == "Bacia"],
        chunk_size=2,
        recent_first=True,
    ))

    assert [job.ID for job in jobs] == sorted(job.ID for job in jobs)


def test_get_station_ids_filters_by_series_and_stations(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas",
            StationID=station,
            FromDate=datetime(2020, 1, 1),
            ToDate=datetime(2021, 1, 1),
            Status=1,
        )
        for station in range(1, 4)
    ])
    insert_jobs([
        SeriesJobs(
            HidroTable="ResumoDescarga",
            StationID=1,
            FromDate=datetime(2020, 1, 1),
            ToDate=datetime(2021, 1, 1),
            Status=1,
        )
    ])

    assert get_station_ids("Chuvas") == {1, 2, 3}
    assert get_station_ids("Chuvas", [2]) == {2}
    assert get_station_ids("ResumoDescarga") == {1}


def test_insert_jobs_bulk_applies_series_defaults(client_db):
    jobs = [
        SeriesJobs(
            HidroTable="Chuvas",
            StationID=station,
            FromDate=datetime(2020, 1, 1),
            ToDate=datetime(2021, 1, 1),
            Status=1,
        )
        for station in range(1, 6)
    ]

    insert_jobs_bulk(jobs)

    session = client_db.get_session()
    try:
        saved = session.query(SeriesJobs).order_by(SeriesJobs.StationID).all()
        assert len(saved) == 5
        assert all(job.ID is not None for job in saved)
        assert all(job.Retries == 0 for job in saved)
    finally:
        session.close()


def test_insert_jobs_bulk_applies_base_defaults(client_db):
    insert_jobs_bulk([BaseJobs(HidroTable="Bacia", Status=1)])

    session = client_db.get_session()
    try:
        saved = session.query(BaseJobs).one()
        assert saved.LastCheck is not None
    finally:
        session.close()


def test_update_job_mappings_updates_by_primary_key(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas",
            StationID=1,
            FromDate=datetime(2020, 1, 1),
            ToDate=datetime(2021, 1, 1),
            Status=1,
        )
    ])

    session = client_db.get_session()
    job_id = session.query(SeriesJobs.ID).scalar()
    session.close()

    update_job_mappings("Chuvas", [{
        "ID":      job_id,
        "Status":  5,
        "Retries": 3,
    }])

    session = client_db.get_session()
    try:
        job = session.query(SeriesJobs).filter(SeriesJobs.ID == job_id).one()
        assert job.Status == 5
        assert job.Retries == 3
    finally:
        session.close()


def test_update_series_job_reconciles_stale_window_within_one_year(
        client_db, monkeypatch):
    """A stale short window must not be stretched past the API limit."""

    import hidrocli.jobs.runner as runner

    insert_jobs([SeriesJobs(
        HidroTable="Chuvas", StationID=838020,
        FromDate=datetime(1911, 5, 1), ToDate=datetime(1911, 5, 1),
        Status=JobStatus.PENDING.value, Retries=0,
    )])

    rows = [(
        838020,
        datetime(2019, 6, 1), datetime(2100, 1, 1),
        datetime(1911, 5, 1), datetime(1911, 5, 1),
    )]

    with patch.object(runner, "get_period") as get_period:
        get_period.return_value.scalars.return_value.all.return_value = [838020]
        get_period.return_value.all.return_value = rows
        monkeypatch.setattr(
            runner, "_yesterday", lambda: datetime(2026, 11, 27)
        )
        runner.update_series_job(runner.JobConfig.Series.RAIN)

    session = client_db.get_session()
    try:
        jobs = session.query(SeriesJobs).all()
    finally:
        session.close()

    assert jobs
    assert all(
        (job.ToDate - job.FromDate).days <= 366
        for job in jobs
    )
    assert any(
        job.FromDate == datetime(1911, 5, 1)
        and job.ToDate == datetime(1911, 5, 1)
        for job in jobs
    )


def test_series_job_check_rejects_window_over_one_year(client_db):
    session = client_db.get_session()
    try:
        session.add(SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2021, 1, 2),
            Status=JobStatus.PENDING.value,
        ))
        with pytest.raises(IntegrityError):
            session.commit()
    finally:
        session.rollback()
        session.close()


def test_series_job_check_rejects_reversed_window(client_db):
    session = client_db.get_session()
    try:
        session.add(SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2021, 1, 1), ToDate=datetime(2020, 1, 1),
            Status=JobStatus.PENDING.value,
        ))
        with pytest.raises(IntegrityError):
            session.commit()
    finally:
        session.rollback()
        session.close()


def test_series_job_check_accepts_one_year_boundary(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2021, 1, 1),
            Status=JobStatus.PENDING.value,
        ),
        SeriesJobs(
            HidroTable="Chuvas", StationID=2,
            FromDate=datetime(2020, 1, 1), ToDate=datetime(2020, 1, 1),
            Status=JobStatus.PENDING.value,
        ),
    ])
    session = client_db.get_session()
    try:
        assert session.query(SeriesJobs).count() == 2
    finally:
        session.close()


def test_series_job_check_rejects_bulk_window_update(client_db):
    """The former reset path cannot reintroduce an oversized window."""

    insert_jobs([SeriesJobs(
        HidroTable="Chuvas", StationID=1,
        FromDate=datetime(2020, 6, 1), ToDate=datetime(2021, 1, 1),
        Status=JobStatus.PENDING.value,
    )])
    session = client_db.get_session()
    try:
        with pytest.raises(IntegrityError):
            session.query(SeriesJobs).filter(
                SeriesJobs.StationID == 1
            ).update(
                {SeriesJobs.ToDate: datetime(2026, 11, 26)},
                synchronize_session=False,
            )
            session.commit()
    finally:
        session.rollback()
        session.close()


def test_series_job_delete_still_works(client_db):
    insert_jobs([SeriesJobs(
        HidroTable="Chuvas", StationID=1,
        FromDate=datetime(2020, 6, 1), ToDate=datetime(2021, 1, 1),
        Status=JobStatus.PENDING.value,
    )])
    session = client_db.get_session()
    try:
        session.query(SeriesJobs).filter(SeriesJobs.StationID == 1).delete()
        session.commit()
        assert session.query(SeriesJobs).count() == 0
    finally:
        session.close()


def test_create_job_filters_restricts_to_requested_date_window(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=station,
            FromDate=start, ToDate=end, Status=1,
        )
        for station, start, end in [
            (1, datetime(2020, 1, 1), datetime(2021, 1, 1)),
            (2, datetime(2021, 1, 1), datetime(2022, 1, 1)),
            (3, datetime(2019, 1, 1), datetime(2020, 1, 1)),
        ]
    ])

    filters = create_job_filters(
        "Chuvas", [1], last_check=False,
        initial_date=datetime(2020, 1, 1),
        final_date=datetime(2021, 1, 1),
    )

    session = client_db.get_session()
    try:
        stations = [
            job.StationID
            for job in session.query(SeriesJobs).filter(*filters).all()
        ]
    finally:
        session.close()

    assert stations == [1]


def test_update_series_job_windows_updates_overlap_in_database(client_db):
    from hidrocli.jobs.runner import JobConfig, update_series_job_windows

    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2020, 6, 1), ToDate=datetime(2021, 6, 1),
            Status=5, Retries=2,
        )
    ])

    update_series_job_windows(
        JobConfig.Series.RAIN,
        [(1, datetime(2020, 1, 1), datetime(2021, 1, 1))],
    )

    session = client_db.get_session()
    try:
        job = session.query(SeriesJobs).one()
        assert job.FromDate == datetime(2020, 1, 1)
        assert job.ToDate   == datetime(2021, 1, 1)
        assert job.Status   == JobConfig.Status.PENDING.value
        assert job.Retries  == 0
    finally:
        session.close()


def test_get_telemetry_job_keys(client_db):
    insert_jobs([
        TelemetryJobs(
            HidroTable="Telemetria", StationID=1,
            Date=datetime(2024, 1, 1), Range="DIAS_30",
            Status=1, Retries=0,
        ),
        TelemetryJobs(
            HidroTable="Telemetria", StationID=2,
            Date=datetime(2024, 2, 1), Range="DIAS_7",
            Status=5, Retries=3,
        ),
    ])

    result = get_telemetry_job_keys("Telemetria", [1, 2, 3])

    assert set(result) == {
        (1, datetime(2024, 1, 1).date()),
        (2, datetime(2024, 2, 1).date()),
    }
    assert result[(1, datetime(2024, 1, 1).date())][1] == "DIAS_30"
    assert result[(2, datetime(2024, 2, 1).date())][1] == "DIAS_7"


def test_create_job_filters_uses_telemetry_date_column(client_db):
    insert_jobs([
        TelemetryJobs(
            HidroTable="Telemetria", StationID=1,
            Date=datetime(2020, 1, 1), Range="DIAS_30", Status=1,
        ),
        TelemetryJobs(
            HidroTable="Telemetria", StationID=1,
            Date=datetime(2021, 1, 1), Range="DIAS_30", Status=1,
        ),
        TelemetryJobs(
            HidroTable="Telemetria", StationID=2,
            Date=datetime(2020, 6, 1), Range="DIAS_30", Status=1,
        ),
    ])

    filters = create_job_filters(
        "Telemetria", [1], last_check=False, stations=[1],
        initial_date=datetime(2019, 1, 1),
        final_date=datetime(2020, 12, 31),
    )

    session = client_db.get_session()
    try:
        dates = [
            job.Date
            for job in session.query(TelemetryJobs).filter(*filters).all()
        ]
    finally:
        session.close()

    assert dates == [datetime(2020, 1, 1)]


def test_get_job_windows_reads_dates(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2021, 1, 1), ToDate=datetime(2021, 12, 31),
            Status=1,
        ),
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2022, 1, 1), ToDate=datetime(2022, 12, 31),
            Status=1,
        ),
        SeriesJobs(
            HidroTable="Cotas", StationID=1,
            FromDate=datetime(2021, 1, 1), ToDate=datetime(2021, 12, 31),
            Status=1,
        ),
    ])

    assert get_job_windows("Chuvas", [1]) == {
        (1, datetime(2021, 1, 1), datetime(2021, 12, 31)),
        (1, datetime(2022, 1, 1), datetime(2022, 12, 31)),
    }


def test_get_jobs_by_station_groups_jobs(client_db):
    insert_jobs([
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2021, 1, 1), ToDate=datetime(2021, 12, 31),
            Status=1,
        ),
        SeriesJobs(
            HidroTable="Chuvas", StationID=1,
            FromDate=datetime(2022, 1, 1), ToDate=datetime(2022, 12, 31),
            Status=1,
        ),
        SeriesJobs(
            HidroTable="Chuvas", StationID=2,
            FromDate=datetime(2021, 1, 1), ToDate=datetime(2021, 12, 31),
            Status=1,
        ),
    ])

    grouped = get_jobs_by_station("Chuvas", [1, 2])

    assert set(grouped) == {1, 2}
    assert [job.StationID for job in grouped[1]] == [1, 1]
    assert [job.StationID for job in grouped[2]] == [2]


def test_update_jobs_closes_session_when_commit_fails(monkeypatch):
    """A failed job write must release its SQLite lock before retrying."""

    import hidrocli.database.client as client_module
    import hidrocli.database.retry as retry_module
    from sqlalchemy.exc import OperationalError

    class FakeSession:
        def __init__(self):
            self.closed = False

        def bulk_update_mappings(self, *args, **kwargs):
            pass

        def commit(self):
            raise OperationalError(
                "UPDATE", {}, Exception("database is locked")
            )

        def close(self):
            self.closed = True

    sessions = []

    class FakeDB:
        def get_session(self):
            session = FakeSession()
            sessions.append(session)
            return session

    monkeypatch.setattr(client_module, "CLIENT_DB", FakeDB())
    monkeypatch.setattr(client_module, "get_job_model", lambda name: object())
    monkeypatch.setattr(retry_module.time, "sleep", lambda seconds: None)

    with pytest.raises(OperationalError):
        client_module.update_jobs([], "Chuvas")

    assert len(sessions) == retry_module.LOCK_ATTEMPTS
    assert all(session.closed for session in sessions)
