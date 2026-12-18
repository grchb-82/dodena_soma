"""Dedicated MariaDB storage, following HI's read-only safety gate pattern."""
import json
import re
from importlib.util import find_spec
from sqlalchemy import create_engine, text, URL
from .const import DATABASE, SCHEMA_VERSION

class DatabaseSafetyError(ValueError): pass
TABLES={'soma_schema':{'id','version'},'soma_settings':{'id','payload'},'soma_records':{'kind','record_key','payload'},'soma_samples':{'metric','stamp','value','unit'}}
DDL=(
 'CREATE TABLE IF NOT EXISTS soma_schema (id INT PRIMARY KEY, version INT NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
 'CREATE TABLE IF NOT EXISTS soma_settings (id INT PRIMARY KEY, payload LONGTEXT NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
 'CREATE TABLE IF NOT EXISTS soma_records (kind VARCHAR(32) NOT NULL, record_key VARCHAR(128) NOT NULL, payload LONGTEXT NOT NULL, PRIMARY KEY(kind,record_key)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
 'CREATE TABLE IF NOT EXISTS soma_samples (metric VARCHAR(128) NOT NULL, stamp DATETIME NOT NULL, value DOUBLE NOT NULL, unit VARCHAR(32) NOT NULL, PRIMARY KEY(metric,stamp)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
)
REQUIRED={'SELECT','INSERT','UPDATE','DELETE','CREATE','ALTER','INDEX','REFERENCES','TRIGGER'}
OPTIONAL={'DROP','CREATE TEMPORARY TABLES','LOCK TABLES','CREATE VIEW','SHOW VIEW','CREATE ROUTINE','ALTER ROUTINE','EXECUTE','EVENT','DELETE HISTORY'}

def check_grants(grants):
    found=set(); escaped=DATABASE.replace('_',r'\_'); scopes={f'{v}.*' for v in (DATABASE,escaped,f'`{DATABASE}`',f'`{escaped}`')}
    for grant in grants:
        match=re.fullmatch(r'GRANT (.+?) ON (.+?) TO (.+)',grant,re.I)
        if not match or re.search(r'WITH\s+(GRANT|ADMIN)\s+OPTION',grant,re.I): raise DatabaseSafetyError('Unsichere Datenbankberechtigung.')
        rights,scope,recipient=match.groups(); rights=rights.upper()
        if re.match(r'PUBLIC(?:\s|$)',recipient,re.I): raise DatabaseSafetyError('Öffentliche Rechte sind nicht zulässig.')
        if scope=='*.*' and rights=='USAGE': continue
        if scope not in scopes: raise DatabaseSafetyError('Fremde oder globale Datenbankrechte.')
        parts=REQUIRED if rights in ('ALL','ALL PRIVILEGES') else set(x.strip() for x in rights.split(','))
        if not parts<=REQUIRED|OPTIONAL: raise DatabaseSafetyError('Unbekannte Datenbankrechte.')
        found.update(parts)
    if not REQUIRED<=found: raise DatabaseSafetyError('Erforderliche Datenbankrechte fehlen.')

def engine_for(data):
    if data.get('database')!=DATABASE or data['username'].strip().lower() in ('','root','service'): raise DatabaseSafetyError('Eigene SOMA-Datenbank und Benutzer erforderlich.')
    driver='mysqldb' if find_spec('MySQLdb') else 'pymysql' if find_spec('pymysql') else None
    if driver is None: raise ImportError('MariaDB driver unavailable')
    return create_engine(URL.create('mysql+'+driver,username=data['username'],password=data['password'],host=data['host'],port=data['port'],database=DATABASE,query={'charset':'utf8mb4'}),hide_parameters=True,pool_pre_ping=True,pool_size=2,max_overflow=0,pool_timeout=10,connect_args={'connect_timeout':5,'read_timeout':10,'write_timeout':10})

def verify(conn):
    selected,version=conn.execute(text('SELECT DATABASE(), VERSION()')).one()
    if selected!=DATABASE or 'mariadb' not in version.lower(): raise DatabaseSafetyError('Falscher Datenbanktyp oder Name.')
    check_grants([r[0] for r in conn.execute(text('SHOW GRANTS'))])
    tables={r[0]:(r[1],r[2]) for r in conn.execute(text('SELECT TABLE_NAME,TABLE_TYPE,ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()'))}
    if set(tables)-TABLES.keys() or any(v!=('BASE TABLE','InnoDB') for v in tables.values()): raise DatabaseSafetyError('Fremde Tabellen oder Speicher-Engine.')
    if conn.execute(text('SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()')).scalar_one(): raise DatabaseSafetyError('Unerwartete Trigger.')
    if conn.execute(text('SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_SCHEMA IS NOT NULL AND REFERENCED_TABLE_SCHEMA<>DATABASE()')).scalar_one(): raise DatabaseSafetyError('Fremde Schlüssel.')
    if not tables:return False
    cols={}
    for t,c in conn.execute(text('SELECT TABLE_NAME,COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()')): cols.setdefault(t,set()).add(c)
    if set(tables)!=set(TABLES) or any(cols.get(k)!=v for k,v in TABLES.items()): raise DatabaseSafetyError('Unvollständiges oder fremdes SOMA-Schema; Backup prüfen.')
    if list(conn.execute(text('SELECT id,version FROM soma_schema LIMIT 2')))!=[(1,SCHEMA_VERSION)]: raise DatabaseSafetyError('Unbekannte Schema-Version.')
    return True

def probe(data):
    engine=engine_for(data)
    try:
        with engine.connect() as conn: verify(conn)
    finally: engine.dispose()

def initialize(data):
    engine=engine_for(data)
    try:
        with engine.begin() as conn:
            if not verify(conn):
                for ddl in DDL: conn.execute(text(ddl))
                conn.execute(text('INSERT INTO soma_schema (id,version) VALUES (1,:v)'),{'v':SCHEMA_VERSION})
            verify(conn)
        return engine
    except Exception:
        engine.dispose(); raise

def encode(value): return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))

def read_settings(engine):
    with engine.connect() as c:
        row=c.execute(text('SELECT payload FROM soma_settings WHERE id=1')).scalar_one_or_none()
    return json.loads(row) if row else {}

def save_settings(engine,settings):
    with engine.begin() as c: c.execute(text('INSERT INTO soma_settings (id,payload) VALUES (1,:p) ON DUPLICATE KEY UPDATE payload=VALUES(payload)'),{'p':encode(settings)})

def records(engine,kind,limit=91):
    with engine.connect() as c:
        rows=c.execute(text('SELECT record_key,payload FROM soma_records WHERE kind=:k ORDER BY record_key DESC LIMIT :n'),{'k':kind,'n':limit}).all()
    return [(k,json.loads(p)) for k,p in reversed(rows)]

def write_records(engine,items,overwrite=True):
    if not items:return
    query='INSERT INTO soma_records (kind,record_key,payload) VALUES (:k,:r,:p) ON DUPLICATE KEY UPDATE '+('payload=VALUES(payload)' if overwrite else 'payload=payload')
    with engine.begin() as c: c.execute(text(query),[{'k':k,'r':r,'p':encode(p)} for k,r,p in items])

def write_samples(engine,stamp,values):
    if not values:return
    with engine.begin() as c: c.execute(text('INSERT INTO soma_samples (metric,stamp,value,unit) VALUES (:m,:s,:v,:u) ON DUPLICATE KEY UPDATE value=VALUES(value),unit=VALUES(unit)'),[{'m':m,'s':stamp,'v':v,'u':u} for m,v,u in values])

def history(engine,metrics,cutoff):
    """Sparse history plus the last state before the requested boundary."""
    from .sampling import GAP
    out={}
    with engine.connect() as c:
        for m in metrics:
            params={'m':m,'s':cutoff}
            rows=list(reversed(c.execute(text('SELECT stamp,value,unit FROM soma_samples '
                               'WHERE metric=:m AND stamp>=:s ORDER BY stamp DESC LIMIT 10000'),params).all()))
            # Avoid inventing a continuous history when the cap truncates data.
            if len(rows)<10000:
                previous=c.execute(text('SELECT stamp,value,unit FROM soma_samples '
                                        'WHERE metric=:m AND stamp<:s ORDER BY stamp DESC LIMIT 1'),params).first()
                if previous:
                    rows.insert(0,previous)
            out[m]=[[t.isoformat()+'Z',None if u==GAP else v,'' if u==GAP else u] for t,v,u in rows]
    return out

def get_record(engine,kind,key):
    with engine.connect() as c:
        value=c.execute(text('SELECT payload FROM soma_records WHERE kind=:k AND record_key=:r'),{'k':kind,'r':key}).scalar_one_or_none()
    return json.loads(value) if value is not None else None


def latest_samples(engine):
    """Return one indexed last point per metric, including missing markers."""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT s.metric,s.stamp,s.value,s.unit FROM soma_samples s
            JOIN (SELECT metric,MAX(stamp) AS stamp FROM soma_samples GROUP BY metric) latest
              ON latest.metric=s.metric AND latest.stamp=s.stamp
        """))
        return {m:(stamp,value,unit) for m,stamp,value,unit in rows}


def write_sparse_samples(engine, rows):
    if not rows:
        return
    with engine.begin() as conn:
        conn.execute(text('INSERT INTO soma_samples (metric,stamp,value,unit) '
                          'VALUES (:m,:s,:v,:u) ON DUPLICATE KEY UPDATE '
                          'value=VALUES(value),unit=VALUES(unit)'),
                     [{'m':m,'s':stamp,'v':v,'u':u} for m,stamp,v,u in rows])


def body_history(engine, cutoff):
    """Raw Tanita records preserve all original measurement timestamps."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT payload FROM soma_records WHERE kind='body' "
                                 "AND record_key>=:cutoff ORDER BY record_key LIMIT 10000"),
                            {'cutoff':cutoff.isoformat()}).all()
    return [json.loads(row[0]) for row in rows]


def first_body(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT MIN(record_key) FROM soma_records WHERE kind='body'")).scalar_one_or_none()


def store_measurement(engine, item, jobs):
    """Atomically persist one new measurement and its intended deliveries."""
    with engine.begin() as conn:
        old = conn.execute(text("SELECT payload FROM soma_records WHERE kind='body' "
                                "AND record_key=:key FOR UPDATE"),
                           {'key':item['Date']}).scalar_one_or_none()
        if old is not None:
            if json.loads(old) != item:
                raise ValueError('Messdatum bereits mit anderen Werten gespeichert.')
            return False
        conn.execute(text("INSERT INTO soma_records (kind,record_key,payload) "
                          "VALUES ('body',:r,:p)"),
                     {'r':item['Date'],'p':encode(item)})
        if jobs:
            conn.execute(text('INSERT INTO soma_records (kind,record_key,payload) '
                              'VALUES (:k,:r,:p) ON DUPLICATE KEY UPDATE payload=payload'),
                         [{'k':k,'r':r,'p':encode(p)} for k,r,p in jobs])
    return True


def due_uploads(engine, target, now, limit=10):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT record_key,payload FROM soma_records
            WHERE kind='upload' AND record_key LIKE :prefix
              AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status'))='pending'
              AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.next_attempt'))<=:now
            ORDER BY record_key LIMIT :limit
        """), {'prefix':target+':%','now':now,'limit':limit}).all()
    return [(key,json.loads(value)) for key,value in rows]


def upload_summary(engine):
    """Recent jobs plus unresolved jobs, without health payloads."""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT record_key,payload FROM soma_records WHERE kind='upload'
            ORDER BY record_key DESC LIMIT 100
        """)).all()
        unresolved = conn.execute(text("""
            SELECT record_key,payload FROM soma_records WHERE kind='upload'
              AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status')) IN
                  ('pending','attempted','sending','review','failed')
            ORDER BY record_key DESC LIMIT 100
        """)).all()
        counts = conn.execute(text("""
            SELECT JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status')),COUNT(*)
            FROM soma_records WHERE kind='upload' GROUP BY 1
        """)).all()
        last = conn.execute(text("""
            SELECT SUBSTRING_INDEX(record_key,':',1),MAX(record_key),
                   MAX(JSON_UNQUOTE(JSON_EXTRACT(payload,'$.updated')))
            FROM soma_records WHERE kind='upload'
            AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status')) IN ('submitted','confirmed')
            GROUP BY 1
        """)).all()
    result = {}
    for key,payload in [*unresolved,*rows]:
        job=json.loads(payload)
        result[key]={'key':key,'status':job.get('status','review'),
                     'reason':job.get('reason',''),'attempts':job.get('attempts',0),
                     'updated':job.get('updated',''),'next_attempt':job.get('next_attempt','')}
    return {'jobs':list(result.values()),'counts':dict(counts),'last':{target:{'measurement':key.split(':',1)[1],'updated':updated} for target,key,updated in last}}
