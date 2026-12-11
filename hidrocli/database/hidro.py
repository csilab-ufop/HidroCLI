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

import logging
logger = logging.getLogger(__name__)

import json
from datetime import date, datetime
from functools import lru_cache
from typing import List

from sqlalchemy import (
    DateTime, Float, Integer, UniqueConstraint,
    and_, insert, or_, select,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from hidrocli.models.hidro import (
    HidroBase, State, Station, VerticalCrossSection, WaterQuality,
)

HIDRO_DB = None

from hidrocli.database import get_hidro_model, get_verify_keys, get_station_periods

_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%H:%M:%S")


def _parse_datetime(value):
    """Return a datetime for an ISO or legacy ANA date string, or None."""

    try:
        return datetime.fromisoformat(value)
    except ValueError:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    return None


def coerce_value(value):
    """Best-effort JSON/date coercion for a raw ANA value."""

    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            parsed = _parse_datetime(value)
            if parsed is not None:
                return parsed
    return value


def _to_datetime(value):
    """Coerce a raw value for a DateTime column."""

    if not isinstance(value, str):
        return value
    parsed = _parse_datetime(value)
    return parsed if parsed is not None else coerce_value(value)


def _to_float(value):
    """Coerce a raw value for a Float column."""

    if not isinstance(value, str):
        return value
    try:
        return float(value)
    except ValueError:
        return coerce_value(value)


def _to_int(value):
    """Coerce a raw value for an integer column."""

    if not isinstance(value, str):
        return value
    try:
        return int(value)
    except ValueError:
        return coerce_value(value)


def _converter(column):
    """Return the coercion function for a model column."""

    if isinstance(column.type, DateTime):
        return _to_datetime
    if isinstance(column.type, Float):
        return _to_float
    if isinstance(column.type, Integer):
        return _to_int
    return coerce_value


def _station_type(value):
    match value:
        case "Fluviometrica":
            return 1
        case "Pluviometrica":
            return 2
        case _:
            raise ValueError(f"Unknown station type: {value}")


def _ana_fields(model):
    """Return ``(attribute, ana_key)`` for every column that declares one."""

    return [
        (column.key, column.info["ana"])
        for column in model.__table__.columns
        if "ana" in column.info
    ]


@lru_cache(maxsize=None)
def _field_plan(job_name):
    """Return ``(attribute, ana_key, converter)`` for every ANA field."""

    model = get_hidro_model(job_name)
    fields = [
        (attr, key, _converter(model.__table__.columns[attr]))
        for attr, key in _ana_fields(model)
    ]

    if job_name == "QualAgua":
        status_model = get_hidro_model("QualAguaStatus")
        fields += [
            (attr, key, _converter(status_model.__table__.columns[attr]))
            for attr, key in _ana_fields(status_model)
            if key != "QualAguaID"
        ]
    if job_name == "PerfilTransversal":
        for attr in ("Cota", "Distancia"):
            column = model.__table__.columns.get(attr)
            fields.append((
                attr, attr,
                _converter(column) if column is not None else coerce_value,
            ))
    return tuple(fields)


def normalize_items(job_name, items):
    """Rename ANA keys to model attributes and coerce types in one pass."""

    if isinstance(items, dict):
        items = [items]

    fields = _field_plan(job_name)

    normalized = []
    for item in items:
        row = {
            key: value for key, value in item.items()
            if str(key).startswith("_")
        }
        row.update({
            attr: converter(item[key])
            for attr, key, converter in fields
            if key is not None and key in item
        })
        if job_name == "Estacao":
            row["TipoEstacao"] = _station_type(item.get("Tipo_Estacao"))
        normalized.append(row)
    return normalized


def insert_hidro(collection: List[HidroBase], expire = True) -> List[HidroBase]:
    """ Insert a list of Hidro ORM Model into Hidro Database"""

    hidro_session = HIDRO_DB.get_session()
    try:
        hidro_session.expire_on_commit = expire
        hidro_session.add_all(collection)
        hidro_session.flush()
        hidro_session.commit()
    finally:
        hidro_session.close()
    return collection


def make_vertical_cross_section(item: dict, parent_id: int):
    """Build a vertical cross-section row linked to its parent section."""

    return VerticalCrossSection.from_json(item, parent_id)


def get_states() -> State:
    """ Returns registered States in Hidro Database. """

    hidro_session = HIDRO_DB.get_session()
    try:
        return hidro_session.query(State).filter(
            State.CodigoIBGE.isnot(None)
        ).all()
    finally:
        hidro_session.close()


def get_period(model_name: str, only_code=False, with_null_end_date=False,
               cutoff=None):
    """ Return stations with initial and final periods for a given table.

    ``with_null_end_date`` includes periods that are open or whose end is after
    ``cutoff`` (default: now), so future inventory ends are treated as active.
    """

    statement = _create_period_statement(
        model_name, only_code, with_null_end_date, cutoff,
    )
    hidro_session = HIDRO_DB.get_session()
    try:
        return hidro_session.execute(statement)
    finally:
        hidro_session.close()


def get_telemetry_stations(station_codes=None):
    """Return stations that have an inventory telemetry period.

    Yields ``(Codigo, PeriodoTelemetricaInicio, PeriodoTelemetricaFim)`` rows
    for stations whose start date is known. When ``station_codes`` is given,
    only those codes are returned.
    """

    hidro_session = HIDRO_DB.get_session()
    try:
        query = hidro_session.query(
            Station.Codigo,
            Station.PeriodoTelemetricaInicio,
            Station.PeriodoTelemetricaFim,
        ).filter(
            Station.PeriodoTelemetricaInicio.isnot(None),
        )
        if station_codes:
            station_codes = [int(code) for code in station_codes]
            query = query.filter(Station.Codigo.in_(station_codes))
        return query.all()
    finally:
        hidro_session.close()


def normalize_periods(period_pairs, today=None):
    """Return valid, merged intervals and the invalid source pairs.

    A pair with no start is ignored. Reversed pairs and starts after ``today``
    are returned as invalid. Overlapping or adjacent finite intervals merge;
    finite disjoint intervals stay separate. If any valid pair has no end, all
    valid pairs merge into one open-ended interval starting at the earliest
    start.

    Returns ``(intervals, invalid)`` where each interval is ``(start, end)``
    and ``end`` may be ``None``.
    """

    cutoff = today or datetime.now()
    if isinstance(cutoff, date) and not isinstance(cutoff, datetime):
        cutoff = datetime.combine(cutoff, datetime.min.time())

    valid = []
    invalid = []
    for pair in period_pairs or ():
        if not pair or len(pair) != 2:
            continue
        start = _period_datetime(pair[0])
        end = _period_datetime(pair[1])
        if start is None:
            continue
        if end is not None and start > end:
            invalid.append((start, end))
            continue
        if start > cutoff:
            invalid.append((start, end))
            continue
        valid.append((start, end))

    if not valid:
        return [], invalid

    if any(end is None for _, end in valid):
        return [(min(start for start, _ in valid), None)], invalid

    valid.sort()
    merged = []
    for start, end in valid:
        if not merged:
            merged.append([start, end])
            continue
        previous_end = merged[-1][1]
        if start <= previous_end:
            if end > previous_end:
                merged[-1][1] = end
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged], invalid


def _period_datetime(value):
    """Coerce a station-period value to ``datetime`` or ``None``."""

    if value is None:
        return None
    value = coerce_value(value)
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    return None


def _create_period_statement(model_name, only_code: bool,
                             with_null_end_date: bool, cutoff=None):
    cutoff = cutoff or datetime.now()
    columns = [Station.Codigo]
    start_columns = []
    end_columns = []
    for start_attr, end_attr in get_station_periods(model_name):
        start_col = getattr(Station, start_attr)
        end_col   = getattr(Station, end_attr)
        start_columns.append(start_col)
        end_columns.append(end_col)
        if not only_code:
            columns.extend([start_col, end_col])

    statement = select(*columns).where(
        or_(*(column.isnot(None) for column in start_columns))
    )
    if with_null_end_date:
        statement = statement.where(
            or_(*(
                and_(
                    start_col.isnot(None),
                    start_col <= cutoff,
                    or_(end_col.is_(None), end_col > cutoff),
                )
                for start_col, end_col in zip(start_columns, end_columns)
            ))
        )
    return statement


@lru_cache(maxsize=None)
def _mapping_keys(model):
    """Return the model columns written by ``_row_mapping``."""

    return tuple(
        column.key for column in model.__table__.columns
        if column.key not in ("RegistroID", "DataIns")
    )


def _row_mapping(model, item):
    """Return one normalized item as a model-column mapping.

    Mirrors :meth:`HidroBaseModel.from_json` without building an ORM instance,
    so the writer can hand the mapping straight to a Core bulk insert.
    """

    return {key: item.get(key) for key in _mapping_keys(model)}


def _existing_key_rows(model, verify_keys, chunk, session):
    """Return ``{key_tuple: RegistroID}`` using NULL-safe key matching.

    SQL ``IN`` does not match NULL values, so columns that contain a NULL in
    any item are omitted from the broad lookup. The returned rows are then
    matched against the full key tuple in Python, where ``None == None``.
    """

    key_columns = [getattr(model, key) for key in verify_keys]
    filters = []
    for key in verify_keys:
        values = [item.get(key) for item in chunk]
        if any(value is None for value in values):
            continue
        filters.append(getattr(model, key).in_(values))

    if filters:
        rows = (
            session.query(model.RegistroID, *key_columns)
            .filter(*filters)
            .all()
        )
        return {tuple(row[1:]): row[0] for row in rows}

    # Fallback for chunks where every candidate key column has a NULL.
    found = {}
    for item in chunk:
        conditions = []
        for key in verify_keys:
            value = item.get(key)
            column = getattr(model, key)
            conditions.append(
                column.is_(None) if value is None else column == value
            )
        row = (
            session.query(model.RegistroID)
            .filter(*conditions)
            .first()
        )
        if row is not None:
            found[tuple(item.get(key) for key in verify_keys)] = row[0]
    return found


@lru_cache(maxsize=None)
def _conflict_keys(model, verify_keys):
    """Return unique-constraint columns usable for ON CONFLICT, or None."""

    for constraint in model.__table__.constraints:
        if not isinstance(constraint, UniqueConstraint):
            continue
        columns = tuple(column.name for column in constraint.columns)
        if columns == verify_keys:
            return columns
    return None


def _upsert_select_items(model, items, verify_keys, session) -> int:
    """Upsert by selecting existing keys and updating their rows."""

    table         = model.__table__
    select_chunk  = max(1, 20_000 // max(1, len(verify_keys)))
    mapping_chunk = max(1, 200_000 // max(1, len(table.columns)))
    chunk_size    = min(select_chunk, mapping_chunk)

    new_entries   = []
    processed     = set()

    for start in range(0, len(items), chunk_size):
        chunk = items[start:start + chunk_size]
        existing = _existing_key_rows(
            model, verify_keys, chunk, session,
        )

        updates = []
        for item in chunk:
            key = tuple(item.get(attr) for attr in verify_keys)
            if key in processed:
                continue
            processed.add(key)

            row_id = existing.get(key)
            if row_id is None:
                new_entries.append(_row_mapping(model, item))
                continue

            mapping = _row_mapping(model, item)
            mapping["RegistroID"] = row_id
            updates.append(mapping)

        if updates:
            session.bulk_update_mappings(model, updates)
            session.commit()
            logger.verbose(
                f"Updated {len(updates)} {model.__tablename__} rows."
            )

    for start in range(0, len(new_entries), mapping_chunk):
        session.execute(
            insert(table), new_entries[start:start + mapping_chunk]
        )
    if new_entries:
        session.commit()
    return len(new_entries)


def _upsert_conflict_items(model, items, verify_keys, conflict_keys,
                           return_inserted, session) -> int:
    """Upsert eligible models with SQLite ``ON CONFLICT DO UPDATE``."""

    table        = model.__table__
    mapping_keys = _mapping_keys(model)
    update_keys  = [key for key in mapping_keys if key not in conflict_keys]
    insert_stmt  = sqlite_insert(table)
    statement    = insert_stmt.on_conflict_do_update(
        index_elements=conflict_keys,
        set_={key: insert_stmt.excluded[key] for key in update_keys},
    )

    unique_items = []
    seen = set()
    for item in items:
        key = tuple(item.get(attr) for attr in verify_keys)
        if key in seen:
            continue
        seen.add(key)
        unique_items.append(item)

    new_count = 0
    if return_inserted:
        select_chunk = max(1, 20_000 // max(1, len(verify_keys)))
        existing = {}
        for start in range(0, len(unique_items), select_chunk):
            existing.update(_existing_key_rows(
                model, verify_keys,
                unique_items[start:start + select_chunk], session,
            ))
        new_count = sum(
            1 for item in unique_items
            if tuple(item.get(attr) for attr in verify_keys) not in existing
        )

    mapping_chunk = max(1, 200_000 // max(1, len(table.columns)))
    for start in range(0, len(unique_items), mapping_chunk):
        chunk = unique_items[start:start + mapping_chunk]
        if any(
            item.get(key) is None
            for item in chunk for key in conflict_keys
        ):
            _upsert_select_items(model, chunk, verify_keys, session)
            continue
        session.execute(
            statement, [_row_mapping(model, item) for item in chunk]
        )
        session.commit()
    return new_count


def upsert_items(job_name: str, items, *, return_inserted: bool = True) -> int:
    """Insert or update ``items`` for the job's Hidro model.

    Models whose unique constraint matches the upsert identity use SQLite
    ``ON CONFLICT DO UPDATE``. Other models keep the select/update path.
    ``return_inserted`` controls the extra lookup for ON CONFLICT models;
    fallback models always compute it because they need the existing IDs.
    """

    if not items:
        return 0

    model         = get_hidro_model(job_name)
    verify_keys   = tuple(get_verify_keys(job_name))
    conflict_keys = _conflict_keys(model, verify_keys)
    hidro_session = HIDRO_DB.get_session()
    try:
        if conflict_keys is not None:
            return _upsert_conflict_items(
                model, items, verify_keys, conflict_keys,
                return_inserted, hidro_session,
            )
        return _upsert_select_items(
            model, items, verify_keys, hidro_session,
        )
    finally:
        hidro_session.close()


def get_registro_ids(job_name: str, items):
    """Return the local ``RegistroID`` for items already written to Hidro DB.

    The result follows the order of ``items`` and contains ``None`` for rows
    that could not be matched.
    """

    if not items:
        return []

    model       = get_hidro_model(job_name)
    verify_keys = get_verify_keys(job_name)
    key_names   = list(verify_keys)

    select_chunk = max(1, 20_000 // max(1, len(key_names)))
    found        = {}

    hidro_session = HIDRO_DB.get_session()
    try:
        for start in range(0, len(items), select_chunk):
            chunk = items[start:start + select_chunk]
            found.update(_existing_key_rows(
                model, verify_keys, chunk, hidro_session,
            ))
    finally:
        hidro_session.close()

    return [
        found.get(tuple(item.get(attr) for attr in key_names))
        for item in items
    ]


def get_qual_agua_ids(items):
    """Return existing QualAgua ``(station, date) -> RegistroID`` mappings."""

    if not items:
        return {}

    codes = list({item["EstacaoCodigo"] for item in items})
    dates = list({item["Data"] for item in items})

    hidro_session = HIDRO_DB.get_session()
    try:
        rows = hidro_session.query(WaterQuality).filter(
            WaterQuality.EstacaoCodigo.in_(codes),
            WaterQuality.Data.in_(dates),
        ).all()
        return {
            (row.EstacaoCodigo, row.Data): row.RegistroID
            for row in rows
        }
    finally:
        hidro_session.close()

