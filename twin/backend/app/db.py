"""Persistence layer (SQLAlchemy Core; SQLite by default, PostgreSQL via DATABASE_URL).

Configuration-type entities (zones, cameras, rules, alerts, cases …) are stored as JSON
documents keyed by (kind, id). Time series used for replay and debrief go to dedicated tables.
"""
import json
from sqlalchemy import (create_engine, MetaData, Table, Column, String, Text, Integer, Float,
                        select, delete, insert, func, and_)
from .config import DATABASE_URL, now_iso

engine = create_engine(DATABASE_URL, future=True,
                       connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
meta = MetaData()

docs = Table("docs", meta,
             Column("kind", String(40), primary_key=True),
             Column("id", String(80), primary_key=True),
             Column("data", Text, nullable=False),
             Column("updated", String(40)))

density_history = Table("density_history", meta,
                        Column("id", Integer, primary_key=True, autoincrement=True),
                        Column("tsec", Integer, index=True),
                        Column("zone_id", String(40), index=True),
                        Column("density", Float), Column("count", Integer),
                        Column("coverage", Float), Column("cls", String(12)), Column("risk", Float),
                        Column("forecast30", Float))

event_log = Table("event_log", meta,
                  Column("id", Integer, primary_key=True, autoincrement=True),
                  Column("tsec", Integer, index=True),
                  Column("kind", String(40)), Column("ref", String(80), index=True),
                  Column("text", Text), Column("data", Text))

audit = Table("audit", meta,
              Column("id", Integer, primary_key=True, autoincrement=True),
              Column("real_ts", String(40)), Column("tsec", Integer),
              Column("user", String(60)), Column("role", String(10)),
              Column("action", String(80)), Column("entity", String(40)), Column("ref", String(80)),
              Column("before", Text), Column("after", Text))

qa_log = Table("qa_log", meta,
               Column("id", Integer, primary_key=True, autoincrement=True),
               Column("real_ts", String(40)), Column("tsec", Integer), Column("user", String(60)),
               Column("question", Text), Column("answer", Text), Column("tools", Text),
               Column("confidence", Float), Column("engine", String(60)))


# ---- Metafusion ICCC (additive tables; nothing above is changed)
mf_alert_raw = Table("mf_alert_raw", meta,
                     Column("alert_id", String(80), primary_key=True),
                     Column("received_at", String(40)), Column("twin_tsec", Integer),
                     Column("source_ip", String(60)), Column("status", String(20)),      # accepted | rejected | duplicate-counted
                     Column("reason", Text), Column("sha256", String(64)),
                     Column("delivery_count", Integer), Column("payload", Text))          # the original JSON, unchanged

mf_alert = Table("mf_alert", meta,
                 Column("alert_id", String(80), primary_key=True),
                 Column("twin_tsec", Integer, index=True), Column("ts_utc", String(40)), Column("ts_ist", String(40)),
                 Column("event_type", String(40)), Column("mf_event_type", String(80)), Column("task_id", String(40)),
                 Column("priority", String(4)), Column("severity", String(12)), Column("score", Float),
                 Column("mf_camera_id", String(80), index=True), Column("twin_camera_id", String(80)), Column("zone_id", String(40)),
                 Column("lon", Float), Column("lat", Float), Column("place_method", String(30)),
                 Column("object_type", String(60)), Column("object_label", String(120)),
                 Column("crowd_estimate", Integer), Column("threshold", Integer), Column("avg_count", Float),
                 Column("region", String(60)), Column("crowd_status", String(20)),
                 Column("twin_alert_id", String(40)), Column("evidence", String(20)), Column("test", Integer))

mf_correlation = Table("mf_correlation", meta,
                       Column("id", Integer, primary_key=True, autoincrement=True),
                       Column("alert_id", String(80), index=True), Column("twin_tsec", Integer, index=True),
                       Column("zone_id", String(40)), Column("twin_camera_id", String(80)),
                       Column("obs_count", Integer), Column("obs_density", Float),
                       Column("sim_count", Float), Column("sim_density", Float), Column("zone_density", Float),
                       Column("zone_cls", String(12)), Column("forecast30", Float), Column("net_inflow_pm", Float),
                       Column("deviation_pct", Float), Column("threshold_pressure", Float),
                       Column("cpi", Float), Column("band", String(12)), Column("explain", Text))


# ---- Pro model face recognition (FRS): person master, watchlists, detections, operator history -----------------
# Biometric data: role-restricted in the API, every read and change audited. Face images live in DATA_DIR/persons.
person_master = Table("person_master", meta,
                      Column("person_id", String(40), primary_key=True), Column("person_name", String(160)),
                      Column("category", String(40)), Column("reference", String(120)), Column("notes", Text),
                      Column("registration_status", String(20)), Column("face_file", String(200)),
                      Column("created", String(40)), Column("created_by", String(80)), Column("updated", String(40)))
person_watchlist = Table("person_watchlist", meta,
                         Column("watchlist_id", String(80), primary_key=True), Column("person_id", String(40), index=True),
                         Column("request_id", String(60)), Column("start_date", String(40)), Column("end_date", String(40)),
                         Column("cameras", Text), Column("confidence", Float), Column("status", String(20)),
                         Column("created", String(40)), Column("created_by", String(80)),
                         Column("deleted", String(40)), Column("deleted_by", String(80)), Column("message", Text))
person_detection_events = Table("person_detection_events", meta,
                                Column("alert_id", String(80), primary_key=True), Column("person_id", String(40), index=True),
                                Column("watchlist_id", String(80)), Column("source", String(20)), Column("event_type", String(80)),
                                Column("priority", String(4)), Column("event_timestamp", String(40), index=True),
                                Column("event_score", Float), Column("detection_confidence", Float), Column("label", String(160)),
                                Column("camera_id", String(80), index=True), Column("camera_name", String(160)),
                                Column("twin_camera_id", String(80)), Column("location", String(160)),
                                Column("lon", Float), Column("lat", Float), Column("place_method", String(40)),
                                Column("object_type", String(40)), Column("object_coords", Text), Column("attributes", Text),
                                Column("task_id", String(60)), Column("task_label", String(120)),
                                Column("received", String(40)), Column("processing_status", String(20)))
person_evidence = Table("person_evidence", meta,                 # protected URLs: fetched server-side with the API key only
                        Column("alert_id", String(80), primary_key=True), Column("image_url", Text), Column("frame_url", Text),
                        Column("video_url", Text), Column("blob_url", Text), Column("raw", Text))
person_alert_history = Table("person_alert_history", meta,
                             Column("id", Integer, primary_key=True, autoincrement=True), Column("alert_id", String(80), index=True),
                             Column("ts", String(40)), Column("user", String(80)), Column("action", String(30)), Column("note", Text))


def init_db():
    meta.create_all(engine)


def reset_db():
    meta.drop_all(engine)
    meta.create_all(engine)


def load_kind(kind):
    with engine.connect() as c:
        rows = c.execute(select(docs.c.id, docs.c.data).where(docs.c.kind == kind)).all()
    return {r.id: json.loads(r.data) for r in rows}


def count_docs():
    with engine.connect() as c:
        return c.execute(select(func.count()).select_from(docs)).scalar()


def save_doc(kind, obj, conn=None):
    data = json.dumps(obj, default=str)
    stmt_del = delete(docs).where(and_(docs.c.kind == kind, docs.c.id == str(obj["id"])))
    stmt_ins = insert(docs).values(kind=kind, id=str(obj["id"]), data=data, updated=now_iso())
    if conn is not None:
        conn.execute(stmt_del); conn.execute(stmt_ins)
        return
    with engine.begin() as c:
        c.execute(stmt_del); c.execute(stmt_ins)


def save_many(kind, objs):
    with engine.begin() as c:
        for o in objs:
            save_doc(kind, o, c)


def delete_doc(kind, id_):
    with engine.begin() as c:
        c.execute(delete(docs).where(and_(docs.c.kind == kind, docs.c.id == str(id_))))


def add_density_rows(rows):
    if rows:
        with engine.begin() as c:
            c.execute(insert(density_history), rows)


def query_density(t0, t1, zone_id=None):
    q = select(density_history).where(and_(density_history.c.tsec >= t0, density_history.c.tsec <= t1))
    if zone_id:
        q = q.where(density_history.c.zone_id == zone_id)
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(q.order_by(density_history.c.tsec)).all()]


def density_range():
    with engine.connect() as c:
        r = c.execute(select(func.min(density_history.c.tsec), func.max(density_history.c.tsec))).one()
    return r[0], r[1]


def log_event(tsec, kind, ref, text, data=None):
    with engine.begin() as c:
        c.execute(insert(event_log).values(tsec=tsec, kind=kind, ref=ref, text=text,
                                           data=json.dumps(data or {}, default=str)))


def query_events(t0=None, t1=None, ref=None, limit=2000):
    q = select(event_log)
    if t0 is not None:
        q = q.where(event_log.c.tsec >= t0)
    if t1 is not None:
        q = q.where(event_log.c.tsec <= t1)
    if ref:
        q = q.where(event_log.c.ref == ref)
    with engine.connect() as c:
        rows = c.execute(q.order_by(event_log.c.tsec, event_log.c.id).limit(limit)).all()
    out = []
    for r in rows:
        d = dict(r._mapping)
        d["data"] = json.loads(d["data"] or "{}")
        out.append(d)
    return out


def write_audit(tsec, user, role, action, entity, ref, before=None, after=None):
    with engine.begin() as c:
        c.execute(insert(audit).values(real_ts=now_iso(), tsec=tsec, user=user, role=role, action=action,
                                       entity=entity, ref=str(ref) if ref is not None else None,
                                       before=json.dumps(before, default=str) if before is not None else None,
                                       after=json.dumps(after, default=str) if after is not None else None))


def query_audit(limit=500, entity=None, ref=None):
    q = select(audit)
    if entity:
        q = q.where(audit.c.entity == entity)
    if ref:
        q = q.where(audit.c.ref == ref)
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(q.order_by(audit.c.id.desc()).limit(limit)).all()]


def write_qa(tsec, user, question, answer, tools, confidence, engine_name):
    with engine.begin() as c:
        c.execute(insert(qa_log).values(real_ts=now_iso(), tsec=tsec, user=user, question=question,
                                        answer=answer, tools=json.dumps(tools, default=str),
                                        confidence=confidence, engine=engine_name))


def query_qa(limit=200):
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(select(qa_log).order_by(qa_log.c.id.desc()).limit(limit)).all()]
