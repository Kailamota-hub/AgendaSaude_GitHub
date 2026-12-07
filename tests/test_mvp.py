import unittest,tempfile,threading,json
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from datetime import date,timedelta
from backend import app
class MVP(unittest.TestCase):
    def test_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            old=app.DB_PATH;app.DB_PATH=Path(tmp)/'test.db'
            server=None
            try:
                app.initialize_database();app.initialize_database()
                server=app.ThreadingHTTPServer(('127.0.0.1',0),app.AgendaSaudeHandler)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                def call(path,body=None,token=None,method=None):
                    req=Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json','Authorization':'Bearer '+(token or '')},method=method)
                    try:
                        with urlopen(req,timeout=5) as r:return r.status,json.load(r)
                    except HTTPError as e:return e.code,json.load(e)
                def login(email,pw):return call('/api/login',{'email':email+'@agendasaude.demo','password':pw})[1]['token']
                patient=login('maria','123456');admin=login('admin','Demo2026!');pro=login('profissional','Demo2026!')
                self.assertEqual(call('/api/manage/overview',token=patient)[0],403)
                self.assertEqual(call('/api/manage/availability?doctor_id=2',token=pro)[0],403)
                day=(date.today()+timedelta(days=1));payload={'doctor_id':1,'date':day.isoformat(),'time':'08:00'}
                status,result=call('/api/appointments',payload,patient);self.assertEqual(status,201);aid=result['appointment_id']
                self.assertEqual(call('/api/manage/status',{'id':aid,'status':'CONFIRMADA'},pro)[0],200)
                self.assertEqual(call('/api/appointments',payload,patient)[0],409)
                self.assertEqual(call('/api/manage/availability',{'doctor_id':1,'slots':[]},admin)[0],200)
                self.assertEqual(call('/api/slots?doctor_id=1&date='+day.isoformat())[1]['slots'],[])
                self.assertEqual(call('/api/appointments',{**payload,'time':'09:00'},patient)[0],409)
                self.assertEqual(call('/api/appointments/'+str(aid),token=patient,method='DELETE')[0],200)
                self.assertEqual(call('/api/manage/overview',token=admin)[1]['appointments'][0]['status'],'CANCELADA')
            finally:
                if server:server.shutdown();server.server_close()
                app.DB_PATH=old;app.SESSIONS.clear()
