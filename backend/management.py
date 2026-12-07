"""Extensão de gestão do MVP; migração preserva registros da versão anterior."""
from datetime import date
import sqlite3

APPOINTMENTS_V2_DDL = [
    '''CREATE TABLE appointments_new (id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id),doctor_id INTEGER NOT NULL REFERENCES doctors(id),appointment_date TEXT NOT NULL,appointment_time TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'AGENDADA' CHECK(status IN ('AGENDADA','CONFIRMADA','REALIZADA','CANCELADA')),created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''',
    'INSERT INTO appointments_new SELECT * FROM appointments',
    'DROP TABLE appointments',
    'ALTER TABLE appointments_new RENAME TO appointments',
    'CREATE INDEX idx_appointments_doctor_date ON appointments(doctor_id,appointment_date,status)',
    'CREATE INDEX idx_appointments_user ON appointments(user_id,status)',
    "CREATE UNIQUE INDEX uq_appointments_active_slot ON appointments(doctor_id,appointment_date,appointment_time) WHERE status IN ('AGENDADA','CONFIRMADA','REALIZADA')",
]


def _rebuild(conn, statements):
    """Recria uma tabela pelo procedimento recomendado do SQLite
    (https://www.sqlite.org/lang_altertable.html#otheralter): cria a tabela nova, copia,
    remove a antiga e renomeia a nova. Renomear a tabela ANTIGA reescreveria as FKs filhas
    (ex.: clinical_records.appointment_id) para o nome temporário, que depois é removido."""
    conn.commit()
    conn.execute('PRAGMA foreign_keys=OFF')  # só tem efeito fora de transação
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            for statement in statements:
                conn.execute(statement)
            problems = conn.execute('PRAGMA foreign_key_check').fetchall()
            if problems:
                raise sqlite3.IntegrityError(f'Migração violaria chaves estrangeiras: {[tuple(p) for p in problems[:5]]}')
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.execute('PRAGMA foreign_keys=ON')


# Bancos criados pela branch feature/prontuario-profissional antes da unificação tinham
# users.role ('PACIENTE'/'MEDICO') e users.doctor_id. Converte para o modelo do MVP:
# pacientes viram 'patient'; contas MEDICO de demonstração (senha antiga) são removidas
# quando nada as referencia e recriadas pelo seed com o vínculo doctors.user_id.
USERS_FROM_FEATURE_BRANCH = [
    '''CREATE TABLE users_new (id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,email TEXT NOT NULL UNIQUE,password_salt TEXT NOT NULL,password_hash TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,role TEXT NOT NULL DEFAULT 'patient' CHECK(role IN ('patient','professional','admin')))''',
    '''INSERT INTO users_new (id,name,email,password_salt,password_hash,created_at,role)
       SELECT id,name,email,password_salt,password_hash,created_at,'patient' FROM users u
       WHERE u.role <> 'MEDICO'
          OR EXISTS (SELECT 1 FROM appointments a WHERE a.user_id = u.id)
          OR EXISTS (SELECT 1 FROM clinical_records c WHERE c.patient_id = u.id)''',
    'DROP TABLE users',
    'ALTER TABLE users_new RENAME TO users',
]


def migrate(conn, password_hash, times):
    if 'doctor_id' in [r[1] for r in conn.execute('PRAGMA table_info(users)')]:
        _rebuild(conn, USERS_FROM_FEATURE_BRANCH)
    if 'role' not in [r[1] for r in conn.execute('PRAGMA table_info(users)')]:
        conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'patient' CHECK(role IN ('patient','professional','admin'))")
    if 'user_id' not in [r[1] for r in conn.execute('PRAGMA table_info(doctors)')]:
        conn.execute('ALTER TABLE doctors ADD COLUMN user_id INTEGER REFERENCES users(id)')
    conn.commit()
    if 'CONFIRMADA' not in conn.execute("SELECT sql FROM sqlite_master WHERE name='appointments'").fetchone()[0]:
        _rebuild(conn, APPOINTMENTS_V2_DDL)
    conn.executescript('''CREATE UNIQUE INDEX IF NOT EXISTS uq_doctor_user ON doctors(user_id);
    CREATE TABLE IF NOT EXISTS availability(doctor_id INTEGER REFERENCES doctors(id),weekday INTEGER CHECK(weekday BETWEEN 0 AND 6),time TEXT,PRIMARY KEY(doctor_id,weekday,time));
    CREATE TABLE IF NOT EXISTS availability_initialized(doctor_id INTEGER PRIMARY KEY REFERENCES doctors(id));''')
    for doctor in conn.execute('SELECT id FROM doctors').fetchall():
        d=doctor[0]
        if not conn.execute('SELECT 1 FROM availability_initialized WHERE doctor_id=?',(d,)).fetchone():
            conn.executemany('INSERT INTO availability VALUES(?,?,?)',[(d,w,t) for w in range(7) for t in times])
            conn.execute('INSERT INTO availability_initialized VALUES(?)',(d,))
    for email,name,role in [('admin@agendasaude.demo','Administrador Demo','admin'),('profissional@agendasaude.demo','Profissional Demo','professional')]:
        if not conn.execute('SELECT 1 FROM users WHERE email=?',(email,)).fetchone():
            salt,hashed=password_hash('Demo2026!')
            cur=conn.execute('INSERT INTO users(name,email,password_salt,password_hash,role) VALUES(?,?,?,?,?)',(name,email,salt,hashed,role))
            if role=='professional':
                conn.execute('UPDATE doctors SET user_id=? WHERE id=(SELECT MIN(id) FROM doctors WHERE user_id IS NULL)',(cur.lastrowid,))
    conn.commit()

def allowed_times(conn,doctor_id,day):
    return [r[0] for r in conn.execute('SELECT time FROM availability WHERE doctor_id=? AND weekday=? ORDER BY time',(doctor_id,date.fromisoformat(day).weekday()))]

def identity(h,conn):
    uid=h._require_user()
    if uid is None: return None
    row=conn.execute('SELECT role FROM users WHERE id=?',(uid,)).fetchone()
    if not row or row[0] not in ('admin','professional'):
        h._send_error_json('Acesso restrito.',403); return None
    d=conn.execute('SELECT id FROM doctors WHERE user_id=?',(uid,)).fetchone()
    if row[0]=='professional' and not d:
        h._send_error_json('Profissional sem vínculo.',403); return None
    return row[0],d[0] if d else None

def management_get(h,path,query,connect):
    with connect() as c:
        ident=identity(h,c)
        if not ident:return
        role,d=ident
        where='' if role=='admin' else ' WHERE a.doctor_id=?'
        args=() if role=='admin' else (d,)
        if path=='/api/manage/overview':
            rows=[dict(r) for r in c.execute('SELECT a.id,a.doctor_id,a.appointment_date,a.appointment_time,a.status,u.name AS patient,d.name AS doctor FROM appointments a JOIN users u ON u.id=a.user_id JOIN doctors d ON d.id=a.doctor_id'+where+' ORDER BY a.appointment_date,a.appointment_time',args)]
            doctors=[dict(r) for r in c.execute('SELECT id,name,specialty,active FROM doctors'+('' if role=='admin' else ' WHERE id=?'),args)]
            h._send_json({'appointments':rows,'doctors':doctors,'role':role});return
        if path=='/api/manage/availability':
            target=h._parse_positive_int(query.get('doctor_id',[''])[0])
            if not target or (role!='admin' and target!=d):h._send_error_json('Acesso restrito.',403);return
            h._send_json({'slots':[dict(r) for r in c.execute('SELECT weekday,time FROM availability WHERE doctor_id=? ORDER BY weekday,time',(target,))]});return
        h._send_error_json('Rota não encontrada.',404)

def management_post(h,path,b,connect,times):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        ident=identity(h,c)
        if not ident:return
        role,d=ident
        if path=='/api/manage/status':
            aid=h._parse_positive_int(b.get('id')); status=b.get('status')
            row=c.execute('SELECT * FROM appointments WHERE id=?',(aid,)).fetchone()
            if not row or (role!='admin' and row['doctor_id']!=d):h._send_error_json('Consulta não encontrada.',404);return
            transitions={'AGENDADA':['CONFIRMADA','CANCELADA','REALIZADA'],'CONFIRMADA':['REALIZADA','CANCELADA']}
            if status not in transitions.get(row['status'],[]) or (status=='REALIZADA' and row['appointment_date']>date.today().isoformat()):h._send_error_json('Transição inválida.',400);return
            c.execute('UPDATE appointments SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(status,aid))
        elif path=='/api/manage/availability':
            target=h._parse_positive_int(b.get('doctor_id')); slots=b.get('slots')
            if not target or (role!='admin' and target!=d):h._send_error_json('Acesso restrito.',403);return
            if not c.execute('SELECT 1 FROM doctors WHERE id=?',(target,)).fetchone():h._send_error_json('Profissional não encontrado.',404);return
            if not isinstance(slots,list) or any(not isinstance(x,dict) or type(x.get('weekday')) is not int or not 0<=x['weekday']<=6 or x.get('time') not in times for x in slots):h._send_error_json('Disponibilidade inválida.');return
            c.execute('DELETE FROM availability WHERE doctor_id=?',(target,))
            c.executemany('INSERT OR IGNORE INTO availability VALUES(?,?,?)',[(target,x['weekday'],x['time']) for x in slots])
        else:h._send_error_json('Rota não encontrada.',404);return
        c.commit();h._send_json({'message':'Alteração salva.'})
