"""Dedicated MariaDB storage, following HI's read-only safety gate pattern."""
import json
import re
import secrets
from dataclasses import dataclass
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
LEGACY = 'legacy'
PROFILE_TABLE = 'soma_profiles'
PROFILE_KEYS = {'soma_settings': ('id',), 'soma_records': ('kind', 'record_key'),
                'soma_samples': ('metric', 'stamp')}
PROFILE_COLUMNS = {'profile_id', 'name', 'user_id', 'webhook_token'}
PROFILE_DDL = """CREATE TABLE IF NOT EXISTS soma_profiles (
    profile_id VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    user_id VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL UNIQUE,
    webhook_token VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""


@dataclass(frozen=True)
class ProfileScope:
    """A runtime can only call data operations within this immutable scope."""
    engine: object
    profile_id: str

    def __post_init__(self):
        if not isinstance(self.profile_id, str) or not re.fullmatch(r'legacy|[0-9a-f]{32}', self.profile_id):
            raise ValueError('Ungültiges Profil.')

    def connect(self):
        return self.engine.connect()

    def begin(self):
        return self.engine.begin()

    def params(self, **values):
        return {**values, 'profile': self.profile_id}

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

def schema_state(conn):
    """Read-only safety gate; accept only the exact old, new or resumable layout."""
    selected, version = conn.execute(text('SELECT DATABASE(), VERSION()')).one()
    if selected != DATABASE or 'mariadb' not in version.lower():
        raise DatabaseSafetyError('Falscher Datenbanktyp oder Name.')
    check_grants([r[0] for r in conn.execute(text('SHOW GRANTS'))])
    tables = {r[0]:(r[1],r[2]) for r in conn.execute(text(
        'SELECT TABLE_NAME,TABLE_TYPE,ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()'))}
    if set(tables) - (set(TABLES) | {PROFILE_TABLE}) or any(
            v != ('BASE TABLE','InnoDB') for v in tables.values()):
        raise DatabaseSafetyError('Fremde Tabellen oder Speicher-Engine.')
    if conn.execute(text('SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()')).scalar_one():
        raise DatabaseSafetyError('Unerwartete Trigger.')
    if conn.execute(text('SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_SCHEMA IS NOT NULL AND REFERENCED_TABLE_SCHEMA<>DATABASE()')).scalar_one():
        raise DatabaseSafetyError('Fremde Schlüssel.')
    if not tables:
        return 0
    if not set(TABLES) <= set(tables):
        raise DatabaseSafetyError('Unvollständiges SOMA-Schema; Backup prüfen.')
    columns = {}
    for table, col in conn.execute(text('SELECT TABLE_NAME,COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()')):
        columns.setdefault(table, set()).add(col)
    versions = list(conn.execute(text('SELECT id,version FROM soma_schema LIMIT 2')))
    if versions not in ([(1,1)],[(1,SCHEMA_VERSION)]):
        raise DatabaseSafetyError('Unbekannte Schema-Version.')
    current = versions[0][1]
    primary = {}
    unique = {}
    for table, index, col, non_unique in conn.execute(text(
            'SELECT TABLE_NAME,INDEX_NAME,COLUMN_NAME,NON_UNIQUE FROM information_schema.STATISTICS '
            'WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX')):
        if index == 'PRIMARY':
            primary.setdefault(table, []).append(col)
        if not non_unique:
            unique.setdefault(table, {}).setdefault(index, []).append(col)
    if columns.get('soma_schema') != TABLES['soma_schema'] or primary.get('soma_schema') != ['id']:
        raise DatabaseSafetyError('Ungültige Schema-Tabelle.')
    for table, keys in PROFILE_KEYS.items():
        old = columns.get(table) == TABLES[table] and primary.get(table) == list(keys)
        new = columns.get(table) == TABLES[table] | {'profile_id'} and primary.get(table) == ['profile_id', *keys]
        if not (new or (current == 1 and old)) or set(unique.get(table,{})) != {'PRIMARY'}:
            raise DatabaseSafetyError('Unerwartete Profilstruktur; Backup prüfen.')
    if PROFILE_TABLE in tables:
        indexes = list(unique.get(PROFILE_TABLE, {}).values())
        if (columns.get(PROFILE_TABLE) != PROFILE_COLUMNS or primary.get(PROFILE_TABLE) != ['profile_id']
                or sorted(indexes) != sorted([['profile_id'],['user_id'],['webhook_token']])):
            raise DatabaseSafetyError('Ungültige Profiltabelle.')
        if current == 1 and conn.execute(text("SELECT COUNT(*) FROM soma_profiles WHERE profile_id<>'legacy'")).scalar_one():
            raise DatabaseSafetyError('Unerwartete Profile während Migration.')
    elif current == SCHEMA_VERSION:
        raise DatabaseSafetyError('Profiltabelle fehlt.')
    if current == SCHEMA_VERSION:
        if conn.execute(text("SELECT COUNT(*) FROM soma_profiles WHERE profile_id='legacy'")).scalar_one() != 1:
            raise DatabaseSafetyError('Bestandsprofil fehlt.')
    return current


def verify(conn):
    return bool(schema_state(conn))


def probe(data):
    engine = engine_for(data)
    try:
        with engine.connect() as conn:
            verify(conn)
    finally:
        engine.dispose()


def migrate(conn, token=''):
    """Non-destructive, resumable v1→v2 migration. MariaDB DDL commits implicitly.

    Each ALTER changes columns and primary key together. The schema version is
    advanced only after every table and the unmapped legacy profile exist.
    """
    if schema_state(conn) != 1:
        raise DatabaseSafetyError('Migration benötigt Schema 1.')
    for table, keys in PROFILE_KEYS.items():
        columns = {r[0] for r in conn.execute(text(
            'SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=:table'),
            {'table':table})}
        if 'profile_id' not in columns:
            conn.execute(text(
                f"ALTER TABLE {table} ADD COLUMN profile_id VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin "
                f"NOT NULL DEFAULT 'legacy' FIRST, DROP PRIMARY KEY, ADD PRIMARY KEY (profile_id,{','.join(keys)})"))
    conn.execute(text(PROFILE_DDL))
    conn.execute(text("INSERT INTO soma_profiles (profile_id,name,user_id,webhook_token) "
                      "VALUES ('legacy',:name,NULL,:token) ON DUPLICATE KEY UPDATE profile_id=profile_id"),
                 {'name':'Bestandsprofil','token':token or secrets.token_urlsafe(32)})
    conn.execute(text('UPDATE soma_schema SET version=:v WHERE id=1 AND version=1'), {'v':SCHEMA_VERSION})
    if schema_state(conn) != SCHEMA_VERSION:
        raise DatabaseSafetyError('Profilmigration unvollständig.')


def initialize(data):
    engine = engine_for(data)
    try:
        with engine.connect() as conn:
            if conn.execute(text("SELECT GET_LOCK('dodena_soma_schema',10)")).scalar_one() != 1:
                raise DatabaseSafetyError('Datenbankmigration bereits aktiv.')
            try:
                state = schema_state(conn)
                if state == 0:
                    for ddl in DDL:
                        conn.execute(text(ddl))
                    conn.execute(text('INSERT INTO soma_schema (id,version) VALUES (1,1)'))
                    conn.commit()
                    state = 1
                if state == 1:
                    migrate(conn, data.get('webhook_id',''))
                conn.commit()
                if schema_state(conn) != SCHEMA_VERSION:
                    raise DatabaseSafetyError('Unvollständiges SOMA-Schema.')
            finally:
                conn.execute(text("SELECT RELEASE_LOCK('dodena_soma_schema')"))
        return engine
    except Exception:
        engine.dispose()
        raise


def profiles(engine):
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(
            'SELECT profile_id,name,user_id,webhook_token FROM soma_profiles ORDER BY profile_id')).mappings()]


def create_profile(engine, profile):
    with engine.begin() as conn:
        conn.execute(text('INSERT INTO soma_profiles (profile_id,name,user_id,webhook_token) '
                          'VALUES (:profile_id,:name,:user_id,:webhook_token)'), profile)


def bind_profile(engine, profile_id, name, user_id, token):
    with engine.begin() as conn:
        conn.execute(text('UPDATE soma_profiles SET name=:name,user_id=:user,webhook_token=:token '
                          'WHERE profile_id=:profile'), {'name':name,'user':user_id,'token':token,'profile':profile_id})


def encode(value): return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))

def read_settings(engine):
    with engine.connect() as c:
        row=c.execute(text('SELECT payload FROM soma_settings WHERE profile_id=:profile AND id=1'),engine.params()).scalar_one_or_none()
    return json.loads(row) if row else {}

def save_settings(engine,settings):
    with engine.begin() as c: c.execute(text('INSERT INTO soma_settings (profile_id,id,payload) VALUES (:profile,1,:p) ON DUPLICATE KEY UPDATE payload=VALUES(payload)'),engine.params(p=encode(settings)))

def records(engine,kind,limit=91):
    with engine.connect() as c:
        rows=c.execute(text('SELECT record_key,payload FROM soma_records WHERE profile_id=:profile AND kind=:k ORDER BY record_key DESC LIMIT :n'),engine.params(k=kind,n=limit)).all()
    return [(k,json.loads(p)) for k,p in reversed(rows)]

def write_records(engine,items,overwrite=True):
    if not items:return
    query='INSERT INTO soma_records (profile_id,kind,record_key,payload) VALUES (:profile,:k,:r,:p) ON DUPLICATE KEY UPDATE '+('payload=VALUES(payload)' if overwrite else 'payload=payload')
    with engine.begin() as c: c.execute(text(query),[engine.params(k=k,r=r,p=encode(p)) for k,r,p in items])

def write_samples(engine,stamp,values):
    if not values:return
    with engine.begin() as c: c.execute(text('INSERT INTO soma_samples (profile_id,metric,stamp,value,unit) VALUES (:profile,:m,:s,:v,:u) ON DUPLICATE KEY UPDATE value=VALUES(value),unit=VALUES(unit)'),[engine.params(m=m,s=stamp,v=v,u=u) for m,v,u in values])

def history(engine,metrics,cutoff):
    """Sparse history plus the last state before the requested boundary."""
    from .sampling import GAP
    out={}
    with engine.connect() as c:
        for m in metrics:
            params=engine.params(m=m,s=cutoff)
            rows=list(reversed(c.execute(text('SELECT stamp,value,unit FROM soma_samples '
                               'WHERE profile_id=:profile AND metric=:m AND stamp>=:s ORDER BY stamp DESC LIMIT 10000'),params).all()))
            # Avoid inventing a continuous history when the cap truncates data.
            if len(rows)<10000:
                previous=c.execute(text('SELECT stamp,value,unit FROM soma_samples '
                                        'WHERE profile_id=:profile AND metric=:m AND stamp<:s ORDER BY stamp DESC LIMIT 1'),params).first()
                if previous:
                    rows.insert(0,previous)
            out[m]=[[t.isoformat()+'Z',None if u==GAP else v,'' if u==GAP else u] for t,v,u in rows]
    return out

def get_record(engine,kind,key):
    with engine.connect() as c:
        value=c.execute(text('SELECT payload FROM soma_records WHERE profile_id=:profile AND kind=:k AND record_key=:r'),engine.params(k=kind,r=key)).scalar_one_or_none()
    return json.loads(value) if value is not None else None


def latest_samples(engine):
    """Return one indexed last point per metric, including missing markers."""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT s.metric,s.stamp,s.value,s.unit FROM soma_samples s
            JOIN (SELECT metric,MAX(stamp) AS stamp FROM soma_samples WHERE profile_id=:profile GROUP BY metric) latest
              ON latest.metric=s.metric AND latest.stamp=s.stamp
            WHERE s.profile_id=:profile
        """),engine.params())
        return {m:(stamp,value,unit) for m,stamp,value,unit in rows}


def write_sparse_samples(engine, rows):
    if not rows:
        return
    with engine.begin() as conn:
        conn.execute(text('INSERT INTO soma_samples (profile_id,metric,stamp,value,unit) '
                          'VALUES (:profile,:m,:s,:v,:u) ON DUPLICATE KEY UPDATE '
                          'value=VALUES(value),unit=VALUES(unit)'),
                     [engine.params(m=m,s=stamp,v=v,u=u) for m,stamp,v,u in rows])


def body_history(engine, cutoff):
    """Raw Tanita records preserve all original measurement timestamps."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT payload FROM soma_records WHERE profile_id=:profile AND kind='body' "
                                 "AND record_key>=:cutoff ORDER BY record_key LIMIT 10000"),
                            engine.params(cutoff=cutoff.isoformat())).all()
    return [json.loads(row[0]) for row in rows]


def first_body(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT MIN(record_key) FROM soma_records WHERE profile_id=:profile AND kind='body'"),engine.params()).scalar_one_or_none()


def store_measurement(engine, item, jobs):
    """Atomically persist one new measurement and its intended deliveries."""
    with engine.begin() as conn:
        old = conn.execute(text("SELECT payload FROM soma_records WHERE profile_id=:profile AND kind='body' "
                                "AND record_key=:key FOR UPDATE"),
                           engine.params(key=item['Date'])).scalar_one_or_none()
        if old is not None:
            if json.loads(old) != item:
                raise ValueError('Messdatum bereits mit anderen Werten gespeichert.')
            return False
        conn.execute(text("INSERT INTO soma_records (profile_id,kind,record_key,payload) "
                          "VALUES (:profile,'body',:r,:p)"),
                     engine.params(r=item['Date'],p=encode(item)))
        if jobs:
            conn.execute(text('INSERT INTO soma_records (profile_id,kind,record_key,payload) '
                              'VALUES (:profile,:k,:r,:p) ON DUPLICATE KEY UPDATE payload=payload'),
                         [engine.params(k=k,r=r,p=encode(p)) for k,r,p in jobs])
    return True


def due_uploads(engine, target, now, limit=10):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT record_key,payload FROM soma_records
            WHERE profile_id=:profile AND kind='upload' AND record_key LIKE :prefix
              AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status'))='pending'
              AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.next_attempt'))<=:now
            ORDER BY record_key LIMIT :limit
        """), engine.params(prefix=target+':%',now=now,limit=limit)).all()
    return [(key,json.loads(value)) for key,value in rows]


def upload_summary(engine):
    """Recent jobs plus unresolved jobs, without health payloads."""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT record_key,payload FROM soma_records WHERE profile_id=:profile AND kind='upload'
            ORDER BY record_key DESC LIMIT 100
        """),engine.params()).all()
        unresolved = conn.execute(text("""
            SELECT record_key,payload FROM soma_records WHERE profile_id=:profile AND kind='upload'
              AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status')) IN
                  ('pending','attempted','sending','review','failed')
            ORDER BY record_key DESC LIMIT 100
        """),engine.params()).all()
        counts = conn.execute(text("""
            SELECT JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status')),COUNT(*)
            FROM soma_records WHERE profile_id=:profile AND kind='upload' GROUP BY 1
        """),engine.params()).all()
        last = conn.execute(text("""
            SELECT SUBSTRING_INDEX(record_key,':',1),MAX(record_key),
                   MAX(JSON_UNQUOTE(JSON_EXTRACT(payload,'$.updated')))
            FROM soma_records WHERE profile_id=:profile AND kind='upload'
            AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.status')) IN ('submitted','confirmed')
            GROUP BY 1
        """),engine.params()).all()
    result = {}
    for key,payload in [*unresolved,*rows]:
        job=json.loads(payload)
        result[key]={'key':key,'status':job.get('status','review'),
                     'reason':job.get('reason',''),'attempts':job.get('attempts',0),
                     'updated':job.get('updated',''),'next_attempt':job.get('next_attempt','')}
    return {'jobs':list(result.values()),'counts':dict(counts),'last':{target:{'measurement':key.split(':',1)[1],'updated':updated} for target,key,updated in last}}
