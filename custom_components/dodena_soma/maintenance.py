"""Explicit, bounded cleanup of redundant v0.1.0 poll samples only."""
import hashlib
from datetime import datetime
from sqlalchemy import text
from . import database as db
from .sampling import GAP, legacy_interior

BATCH = 5000


def initialize_boundary(engine):
    if db.get_record(engine, 'maintenance', 'legacy_samples') is None:
        with engine.connect() as conn:
            stamp = conn.execute(text('SELECT MAX(stamp) FROM soma_samples WHERE profile_id=:profile'),engine.params()).scalar_one()
        db.write_records(engine, [('maintenance', 'legacy_samples',
                                   {'cutoff': stamp.isoformat() if stamp else None})], False)


def _candidates(conn, scope, cutoff, tz, lock=False):
    if not cutoff:
        return []
    # Exact five-minute neighbours with identical values and units. No
    # measurement/record tables are modified; only pre-update poll snapshots.
    query = text("""
        SELECT s.metric, s.stamp, p.stamp, n.stamp, s.value, s.unit
        FROM soma_samples s
        JOIN soma_samples p ON p.profile_id=s.profile_id AND p.metric=s.metric
            AND p.stamp=TIMESTAMPADD(MINUTE,-5,s.stamp)
        JOIN soma_samples n ON n.profile_id=s.profile_id AND n.metric=s.metric
            AND n.stamp=TIMESTAMPADD(MINUTE,5,s.stamp)
        WHERE s.profile_id=:profile AND n.stamp<=:cutoff AND s.unit<>:gap
          AND MOD(MINUTE(s.stamp),5)=0 AND SECOND(s.stamp)=0
          AND s.value=p.value AND s.value=n.value
          AND BINARY s.unit=BINARY p.unit AND BINARY s.unit=BINARY n.unit
        ORDER BY s.metric,s.stamp LIMIT :limit
    """ + (" FOR UPDATE" if lock else ""))
    rows = conn.execute(query, scope.params(cutoff=datetime.fromisoformat(cutoff), gap=GAP, limit=BATCH)).all()
    return [(m,s,v,u) for m,s,p,n,v,u in rows if legacy_interior(s,p,n,tz)]


def _token(scope, rows):
    return hashlib.sha256(repr((scope.profile_id, rows)).encode()).hexdigest()


def preview(engine, tz):
    boundary = db.get_record(engine,'maintenance','legacy_samples') or {}
    with engine.connect() as conn:
        rows = _candidates(conn,engine,boundary.get('cutoff'),tz)
    return {'count':len(rows),'token':_token(engine,rows),'limit':BATCH}


def apply(engine, tz, token):
    boundary = db.get_record(engine,'maintenance','legacy_samples') or {}
    with engine.begin() as conn:
        if db.schema_state(conn) != db.SCHEMA_VERSION:
            raise ValueError('SOMA-Datenbankschema fehlt.')
        rows = _candidates(conn,engine,boundary.get('cutoff'),tz,lock=True)
        if token != _token(engine,rows):
            raise ValueError('Bereinigungsvorschau hat sich geändert. Erneut prüfen.')
        if rows:
            deleted=conn.execute(text('DELETE FROM soma_samples WHERE profile_id=:profile AND metric=:m AND stamp=:s '
                              'AND value=:v AND BINARY unit=BINARY :u'),
                         [engine.params(m=m,s=s,v=v,u=u) for m,s,v,u in rows])
            if deleted.rowcount != len(rows):
                raise ValueError('Datensätze geändert; Bereinigung wurde zurückgerollt.')
    return {'count':len(rows)}
