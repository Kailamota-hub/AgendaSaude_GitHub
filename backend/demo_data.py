from datetime import date,timedelta
from app import initialize_database,db_connection,password_hash,AVAILABLE_TIMES

def main():
    initialize_database()
    with db_connection() as c:
        email='dados-ficticios@agendasaude.demo'
        if c.execute('SELECT 1 FROM users WHERE email=?',(email,)).fetchone():
            print('Dados demonstrativos ja existentes.');return
        salt,h=password_hash('Demo2026!')
        uid=c.execute('INSERT INTO users(name,email,password_salt,password_hash) VALUES(?,?,?,?)',('Paciente ficticio - demonstracao',email,salt,h)).lastrowid
        ds=[r[0] for r in c.execute('SELECT id FROM doctors WHERE active=1')]
        for i in range(120):
            day=date.today()+timedelta(days=i*2-190)
            status=['REALIZADA','REALIZADA','CANCELADA','CONFIRMADA','AGENDADA'][i%5] if day<=date.today() else ['AGENDADA','CONFIRMADA','CANCELADA'][i%3]
            c.execute('INSERT OR IGNORE INTO appointments(user_id,doctor_id,appointment_date,appointment_time,status) VALUES(?,?,?,?,?)',(uid,ds[i%len(ds)],day.isoformat(),AVAILABLE_TIMES[i%len(AVAILABLE_TIMES)],status))
    print('Dados ficticios inseridos no SQLite.')
if __name__=='__main__':main()
