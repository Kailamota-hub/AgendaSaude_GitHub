"""Testes de integração da API: sobe o servidor HTTP real em uma porta livre,
com um banco SQLite temporário, e faz requisições de verdade.

Cobre: fechamento das conexões com o banco, horários já passados no dia,
limites do corpo da requisição e dos campos, login sem vazamento por tempo,
validação de e-mail e cabeçalhos de segurança.
"""
from __future__ import annotations

import http.client
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import app  # noqa: E402

DEMO_EMAIL = "maria@agendasaude.demo"
DEMO_PASSWORD = "123456"


class ApiServerTestCase(unittest.TestCase):
    """Base: um servidor e um banco novos para cada classe de teste."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls._patches = [
            mock.patch.object(app, "DB_PATH", Path(cls._tmp.name) / "teste.db"),
            mock.patch.object(app.AgendaSaudeHandler, "log_message", lambda *args: None),
        ]
        for patch in cls._patches:
            patch.start()
        app.initialize_database()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.AgendaSaudeHandler)
        cls.port = cls.server.server_address[1]
        cls._thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls._thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for patch in reversed(cls._patches):
            patch.stop()
        app.SESSIONS.clear()
        # No Windows, isto falharia se alguma conexão com o banco ficasse aberta.
        cls._tmp.cleanup()

    # ---- utilitários -------------------------------------------------------
    def request(self, method, path, body=None, token=None, headers=None, raw_body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        all_headers = dict(headers or {})
        if token:
            all_headers["Authorization"] = f"Bearer {token}"
        data = raw_body
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            all_headers.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=data, headers=all_headers)
            response = conn.getresponse()
            payload = response.read()
            content_type = response.getheader("Content-Type", "")
            parsed = json.loads(payload) if content_type.startswith("application/json") else payload
            return response.status, parsed, response
        finally:
            conn.close()

    def raw_request(self, method, path, header_lines):
        """Envia somente cabeçalhos (sem corpo), para testar Content-Length."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.putrequest(method, path, skip_accept_encoding=True)
            for name, value in header_lines:
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def login(self, email=DEMO_EMAIL, password=DEMO_PASSWORD):
        status, data, _ = self.request("POST", "/api/login", {"email": email, "password": password})
        self.assertEqual(status, 200, data)
        return data["token"]

    @staticmethod
    def future_date(days=30):
        return (datetime.now().date() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------
# Item 1 - toda conexão aberta com o banco precisa ser fechada
# ---------------------------------------------------------------------------
class TrackingConnection(sqlite3.Connection):
    instances: list["TrackingConnection"] = []
    lock = threading.Lock()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.closed = False
        with self.lock:
            TrackingConnection.instances.append(self)

    def close(self):
        self.closed = True
        super().close()


class DatabaseConnectionsAreClosedTest(ApiServerTestCase):
    def setUp(self):
        TrackingConnection.instances.clear()
        real_connect = sqlite3.connect

        def tracking_connect(*args, **kwargs):
            kwargs["factory"] = TrackingConnection
            return real_connect(*args, **kwargs)

        patcher = mock.patch.object(app.sqlite3, "connect", side_effect=tracking_connect)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_all_connections_closed(self, minimum):
        # Algumas respostas de erro são enviadas de dentro do bloco "with";
        # o fechamento acontece logo em seguida, na mesma thread do servidor.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with TrackingConnection.lock:
                instances = list(TrackingConnection.instances)
            if all(conn.closed for conn in instances):
                break
            time.sleep(0.02)
        self.assertGreaterEqual(len(instances), minimum)
        abertas = [conn for conn in instances if not conn.closed]
        self.assertEqual(abertas, [], f"{len(abertas)} de {len(instances)} conexões ficaram abertas")

    def test_db_connection_fecha_em_sucesso_e_em_erro(self):
        with app.db_connection() as conn:
            conn.execute("SELECT 1")
        with self.assertRaises(sqlite3.OperationalError):
            with app.db_connection() as conn:
                conn.execute("SELECT * FROM tabela_que_nao_existe")
        self.assert_all_connections_closed(minimum=2)

    def test_db_connection_faz_rollback_quando_ha_excecao(self):
        with self.assertRaises(RuntimeError):
            with app.db_connection() as conn:
                conn.execute(
                    "INSERT INTO doctors (name, specialty, active) VALUES ('Rollback', 'Teste', 1)"
                )
                raise RuntimeError("falha simulada")
        with app.db_connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM doctors WHERE name = 'Rollback'").fetchone()[0]
        self.assertEqual(count, 0)
        self.assert_all_connections_closed(minimum=2)

    def test_initialize_database_fecha_a_conexao(self):
        app.initialize_database()
        self.assert_all_connections_closed(minimum=1)

    def test_todas_as_rotas_fecham_as_conexoes(self):
        data = self.future_date(40)
        # Rotas públicas
        self.assertEqual(self.request("GET", "/api/doctors")[0], 200)
        self.assertEqual(self.request("GET", f"/api/slots?doctor_id=1&date={data}")[0], 200)
        self.assertEqual(self.request("GET", f"/api/slots?doctor_id=999&date={data}")[0], 404)
        # Cadastro (sucesso e e-mail duplicado -> IntegrityError)
        novo = {"name": "Paciente Conexões", "email": "conexoes@teste.com", "password": "segredo1"}
        self.assertEqual(self.request("POST", "/api/register", novo)[0], 201)
        self.assertEqual(self.request("POST", "/api/register", novo)[0], 409)
        # Login (sucesso, senha errada, e-mail inexistente)
        token = self.login("conexoes@teste.com", "segredo1")
        self.assertEqual(self.request("POST", "/api/login", {"email": "conexoes@teste.com", "password": "x" * 6})[0], 401)
        self.assertEqual(self.request("POST", "/api/login", {"email": "ninguem@teste.com", "password": "x" * 6})[0], 401)
        # Área autenticada
        self.assertEqual(self.request("GET", "/api/me", token=token)[0], 200)
        self.assertEqual(self.request("GET", "/api/appointments", token=token)[0], 200)
        status, criado, _ = self.request("POST", "/api/appointments", {"doctor_id": 1, "date": data, "time": "08:00"}, token)
        self.assertEqual(status, 201, criado)
        self.assertEqual(self.request("POST", "/api/appointments", {"doctor_id": 1, "date": data, "time": "08:00"}, token)[0], 409)
        self.assertEqual(self.request("POST", "/api/appointments", {"doctor_id": 999, "date": data, "time": "08:00"}, token)[0], 404)
        status, outro, _ = self.request("POST", "/api/appointments", {"doctor_id": 1, "date": data, "time": "09:00"}, token)
        self.assertEqual(status, 201, outro)
        consulta = criado["appointment_id"]
        self.assertEqual(self.request("PUT", f"/api/appointments/{consulta}", {"doctor_id": 1, "date": data, "time": "09:00"}, token)[0], 409)
        self.assertEqual(self.request("PUT", f"/api/appointments/{consulta}", {"doctor_id": 999, "date": data, "time": "10:00"}, token)[0], 404)
        self.assertEqual(self.request("PUT", "/api/appointments/99999", {"doctor_id": 1, "date": data, "time": "10:00"}, token)[0], 404)
        self.assertEqual(self.request("PUT", f"/api/appointments/{consulta}", {"doctor_id": 1, "date": data, "time": "10:00"}, token)[0], 200)
        self.assertEqual(self.request("DELETE", f"/api/appointments/{consulta}", token=token)[0], 200)
        self.assertEqual(self.request("DELETE", f"/api/appointments/{consulta}", token=token)[0], 404)
        self.assertEqual(self.request("POST", "/api/logout", {}, token)[0], 200)

        self.assert_all_connections_closed(minimum=20)

    def test_rotas_de_gestao_fecham_as_conexoes(self):
        data = self.future_date(45)
        paciente = self.login()
        admin = self.login("admin@agendasaude.demo", "Demo2026!")
        profissional = self.login("profissional@agendasaude.demo", "Demo2026!")
        status, criado, _ = self.request("POST", "/api/appointments", {"doctor_id": 1, "date": data, "time": "13:00"}, paciente)
        self.assertEqual(status, 201, criado)
        consulta = criado["appointment_id"]
        casos = [
            ("GET", "/api/manage/overview", None, admin, 200),
            ("GET", "/api/manage/overview", None, profissional, 200),
            ("GET", "/api/manage/overview", None, paciente, 403),
            ("GET", "/api/manage/overview", None, None, 401),
            ("GET", "/api/manage/availability?doctor_id=1", None, profissional, 200),
            ("GET", "/api/manage/availability?doctor_id=2", None, profissional, 403),
            ("GET", "/api/manage/rota-inexistente", None, admin, 404),
            ("POST", "/api/manage/status", {"id": consulta, "status": "CONFIRMADA"}, profissional, 200),
            ("POST", "/api/manage/status", {"id": consulta, "status": "AGENDADA"}, admin, 400),
            ("POST", "/api/manage/status", {"id": 99999, "status": "CONFIRMADA"}, admin, 404),
            ("POST", "/api/manage/status", {"id": consulta, "status": "CANCELADA"}, paciente, 403),
            ("POST", "/api/manage/availability", {"doctor_id": 2, "slots": []}, profissional, 403),
            ("POST", "/api/manage/availability", {"doctor_id": 2, "slots": "x"}, admin, 400),
            ("POST", "/api/manage/availability", {"doctor_id": 999, "slots": []}, admin, 404),
            ("POST", "/api/manage/availability", {"doctor_id": 5, "slots": [{"weekday": 0, "time": "08:00"}]}, admin, 200),
            ("POST", "/api/manage/rota-inexistente", {}, admin, 404),
        ]
        for method, path, body, token, esperado in casos:
            with self.subTest(method=method, path=path, esperado=esperado):
                status, data_resp, _ = self.request(method, path, body, token)
                self.assertEqual(status, esperado, data_resp)
        self.assert_all_connections_closed(minimum=len(casos))


# ---------------------------------------------------------------------------
# Fluxo completo continua funcionando (regressão)
# ---------------------------------------------------------------------------
class FullFlowTest(ApiServerTestCase):
    def test_fluxo_agendar_reagendar_cancelar(self):
        token = self.login()
        data = self.future_date(50)

        status, slots, _ = self.request("GET", f"/api/slots?doctor_id=2&date={data}")
        self.assertEqual(status, 200)
        self.assertEqual(slots["slots"], app.AVAILABLE_TIMES)

        status, criado, _ = self.request("POST", "/api/appointments", {"doctor_id": 2, "date": data, "time": "14:00"}, token)
        self.assertEqual(status, 201, criado)
        self.assertIsInstance(criado["appointment_id"], int)

        _, slots, _ = self.request("GET", f"/api/slots?doctor_id=2&date={data}")
        self.assertNotIn("14:00", slots["slots"])

        consulta = criado["appointment_id"]
        status, _, _ = self.request("PUT", f"/api/appointments/{consulta}", {"doctor_id": 2, "date": data, "time": "15:00"}, token)
        self.assertEqual(status, 200)
        _, slots, _ = self.request("GET", f"/api/slots?doctor_id=2&date={data}")
        self.assertIn("14:00", slots["slots"])
        self.assertNotIn("15:00", slots["slots"])

        status, _, _ = self.request("DELETE", f"/api/appointments/{consulta}", token=token)
        self.assertEqual(status, 200)
        _, lista, _ = self.request("GET", "/api/appointments", token=token)
        registro = next(item for item in lista["appointments"] if item["id"] == consulta)
        self.assertEqual(registro["status"], "CANCELADA")
        self.assertEqual(registro["appointment_time"], "15:00")


# ---------------------------------------------------------------------------
# Item 2 - horários que já passaram no dia atual
# ---------------------------------------------------------------------------
class PastTimesTodayTest(ApiServerTestCase):
    HOJE = "2099-03-10"
    AMANHA = "2099-03-11"

    def setUp(self):
        patcher = mock.patch.object(app, "current_datetime", return_value=datetime(2099, 3, 10, 10, 30))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.token = self.login()

    def test_slots_de_hoje_nao_mostram_horarios_passados(self):
        status, data, _ = self.request("GET", f"/api/slots?doctor_id=3&date={self.HOJE}")
        self.assertEqual(status, 200)
        self.assertEqual(data["slots"], ["11:00", "13:00", "14:00", "15:00", "16:00"])

    def test_slots_de_amanha_mostram_grade_completa(self):
        _, data, _ = self.request("GET", f"/api/slots?doctor_id=3&date={self.AMANHA}")
        self.assertEqual(data["slots"], app.AVAILABLE_TIMES)

    def test_nao_agenda_horario_que_ja_passou(self):
        status, data, _ = self.request("POST", "/api/appointments", {"doctor_id": 3, "date": self.HOJE, "time": "09:00"}, self.token)
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "Este horário já passou. Escolha outro horário.")

    def test_agenda_horario_futuro_de_hoje(self):
        status, data, _ = self.request("POST", "/api/appointments", {"doctor_id": 5, "date": self.HOJE, "time": "16:00"}, self.token)
        self.assertEqual(status, 201, data)

    def test_nao_reagenda_para_horario_que_ja_passou(self):
        status, criado, _ = self.request("POST", "/api/appointments", {"doctor_id": 4, "date": self.AMANHA, "time": "08:00"}, self.token)
        self.assertEqual(status, 201, criado)
        status, data, _ = self.request(
            "PUT", f"/api/appointments/{criado['appointment_id']}",
            {"doctor_id": 4, "date": self.HOJE, "time": "10:00"}, self.token,
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "Este horário já passou. Escolha outro horário.")

    def test_horarios_passados_respeitam_a_disponibilidade_semanal(self):
        # 2099-03-10 é uma terça-feira (weekday 1). O profissional 2 atende
        # só 09:00, 11:00 e 15:00 nesse dia; às 10:30, sobram 11:00 e 15:00.
        admin = self.login("admin@agendasaude.demo", "Demo2026!")
        semana = [{"weekday": 1, "time": t} for t in ("09:00", "11:00", "15:00")]
        status, _, _ = self.request("POST", "/api/manage/availability", {"doctor_id": 2, "slots": semana}, admin)
        self.assertEqual(status, 200)
        _, hoje, _ = self.request("GET", f"/api/slots?doctor_id=2&date={self.HOJE}")
        self.assertEqual(hoje["slots"], ["11:00", "15:00"])
        _, semana_que_vem, _ = self.request("GET", "/api/slots?doctor_id=2&date=2099-03-17")
        self.assertEqual(semana_que_vem["slots"], ["09:00", "11:00", "15:00"])
        status, data, _ = self.request("POST", "/api/appointments", {"doctor_id": 2, "date": self.HOJE, "time": "09:00"}, self.token)
        self.assertEqual((status, data["error"]), (400, "Este horário já passou. Escolha outro horário."))
        status, data, _ = self.request("POST", "/api/appointments", {"doctor_id": 2, "date": self.HOJE, "time": "13:00"}, self.token)
        self.assertEqual((status, data["error"]), (409, "Horário fora da disponibilidade."))
        status, data, _ = self.request("POST", "/api/appointments", {"doctor_id": 2, "date": self.HOJE, "time": "15:00"}, self.token)
        self.assertEqual(status, 201, data)

    def test_data_em_formato_alternativo_e_rejeitada(self):
        # "20990310" é hoje no formato ISO compacto; não pode escapar da regra.
        status, _, _ = self.request("POST", "/api/appointments", {"doctor_id": 3, "date": "20990310", "time": "08:00"}, self.token)
        self.assertEqual(status, 400)
        status, _, _ = self.request("GET", "/api/slots?doctor_id=3&date=20990310")
        self.assertEqual(status, 400)


# ---------------------------------------------------------------------------
# Item 3 - Content-Length e tamanho do corpo
# ---------------------------------------------------------------------------
class RequestBodyLimitsTest(ApiServerTestCase):
    def test_content_length_nao_numerico(self):
        for valor in ("abc", "-5", "1.5", "10abc"):
            with self.subTest(valor=valor):
                status, data = self.raw_request("POST", "/api/login", [("Content-Length", valor)])
                self.assertEqual(status, 400)
                self.assertEqual(data["error"], "Cabeçalho Content-Length inválido.")

    def test_corpo_acima_do_limite_retorna_413_sem_ler(self):
        status, data = self.raw_request("POST", "/api/login", [("Content-Length", str(10 * 1024 * 1024))])
        self.assertEqual(status, 413)
        self.assertEqual(data["error"], "Corpo da requisição muito grande.")

    def test_put_tambem_respeita_o_limite(self):
        token = self.login()
        status, _ = self.raw_request(
            "PUT", "/api/appointments/1",
            [("Content-Length", str(app.MAX_BODY_BYTES + 1)), ("Authorization", f"Bearer {token}")],
        )
        self.assertEqual(status, 413)

    def test_corpo_no_limite_e_aceito(self):
        corpo = json.dumps({"email": DEMO_EMAIL, "password": DEMO_PASSWORD, "pad": ""})
        corpo = corpo.replace('"pad": ""', '"pad": "' + "x" * (app.MAX_BODY_BYTES - len(corpo)) + '"')
        self.assertEqual(len(corpo.encode()), app.MAX_BODY_BYTES)
        status, data, _ = self.request("POST", "/api/login", raw_body=corpo.encode(), headers={"Content-Type": "application/json"})
        self.assertEqual(status, 200, data)

    def test_json_invalido_e_corpo_nao_objeto(self):
        status, data, _ = self.request("POST", "/api/login", raw_body=b"{nao e json")
        self.assertEqual((status, data["error"]), (400, "JSON inválido."))
        status, data, _ = self.request("POST", "/api/login", raw_body=b"[1, 2]")
        self.assertEqual((status, data["error"]), (400, "O corpo da requisição deve ser um objeto JSON."))

    def test_sem_corpo_continua_funcionando(self):
        status, data = self.raw_request("POST", "/api/logout", [("Content-Length", "0")])
        self.assertEqual(status, 200, data)


# ---------------------------------------------------------------------------
# Itens 4 e 7 - limites dos campos e validação de e-mail no cadastro
# ---------------------------------------------------------------------------
class RegisterValidationTest(ApiServerTestCase):
    def register(self, name="Paciente Teste", email="novo@teste.com", password="segredo1"):
        return self.request("POST", "/api/register", {"name": name, "email": email, "password": password})

    def test_nome_acima_do_limite(self):
        status, data, _ = self.register(name="N" * (app.MAX_NAME_LENGTH + 1))
        self.assertEqual((status, data["error"]), (400, "O nome deve ter no máximo 120 caracteres."))

    def test_senha_acima_do_limite(self):
        status, data, _ = self.register(password="s" * (app.MAX_PASSWORD_LENGTH + 1))
        self.assertEqual((status, data["error"]), (400, "A senha deve ter no máximo 128 caracteres."))

    def test_valores_no_limite_sao_aceitos_e_permitem_login(self):
        senha = "s" * app.MAX_PASSWORD_LENGTH
        status, data, _ = self.register(name="N" * app.MAX_NAME_LENGTH, email="limite@teste.com", password=senha)
        self.assertEqual(status, 201, data)
        self.login("limite@teste.com", senha)

    def test_email_invalido_e_rejeitado(self):
        for email in ("@.", "a@b", "a@b..com", "a b@c.com"):
            with self.subTest(email=email):
                status, data, _ = self.register(email=email)
                self.assertEqual((status, data["error"]), (400, "Informe um e-mail válido."))

    def test_email_valido_com_maiusculas_e_normalizado(self):
        status, data, _ = self.register(email="  Joana.Silva+UBS@Exemplo.COM.br ")
        self.assertEqual(status, 201, data)
        self.assertEqual(data["user"]["email"], "joana.silva+ubs@exemplo.com.br")
        self.login("joana.silva+ubs@exemplo.com.br", "segredo1")


# ---------------------------------------------------------------------------
# Itens 4 e 6 - login: limite de senha e tempo constante
# ---------------------------------------------------------------------------
class LoginHardeningTest(ApiServerTestCase):
    def test_email_inexistente_tambem_calcula_hash(self):
        with mock.patch.object(app, "verify_password", wraps=app.verify_password) as spy:
            status, _, _ = self.request("POST", "/api/login", {"email": "naoexiste@teste.com", "password": "qualquer"})
        self.assertEqual(status, 401)
        self.assertEqual(spy.call_count, 1)

    def test_mensagem_igual_para_email_inexistente_e_senha_errada(self):
        _, inexistente, _ = self.request("POST", "/api/login", {"email": "naoexiste@teste.com", "password": "qualquer"})
        _, senha_errada, _ = self.request("POST", "/api/login", {"email": DEMO_EMAIL, "password": "errada"})
        self.assertEqual(inexistente, senha_errada)

    def test_tempo_de_resposta_semelhante(self):
        def medir(email):
            inicio = time.perf_counter()
            for _ in range(3):
                self.request("POST", "/api/login", {"email": email, "password": "senhaerrada"})
            return time.perf_counter() - inicio

        medir("aquecimento@teste.com")
        existente = medir(DEMO_EMAIL)
        inexistente = medir("naoexiste@teste.com")
        # Antes da correção o e-mail inexistente respondia ~50x mais rápido.
        self.assertGreater(inexistente, existente * 0.5, (existente, inexistente))

    def test_senha_gigante_nao_e_processada_pelo_pbkdf2(self):
        senha = "x" * 60_000  # cabe no corpo de 64 KB
        with mock.patch.object(app, "password_hash", wraps=app.password_hash) as spy:
            status, data, _ = self.request("POST", "/api/login", {"email": DEMO_EMAIL, "password": senha})
        self.assertEqual((status, data["error"]), (401, "E-mail ou senha inválidos."))
        tamanhos = [len(call.args[0]) for call in spy.call_args_list]
        self.assertTrue(tamanhos, "o login deveria calcular um hash fictício")
        self.assertTrue(all(t <= app.MAX_PASSWORD_LENGTH for t in tamanhos), tamanhos)

    def test_login_normal_continua_funcionando(self):
        token = self.login()
        status, data, _ = self.request("GET", "/api/me", token=token)
        self.assertEqual((status, data["user"]["email"]), (200, DEMO_EMAIL))

    def test_login_retorna_o_perfil_de_cada_usuario(self):
        for email, senha, perfil in (
            (DEMO_EMAIL, DEMO_PASSWORD, "patient"),
            ("profissional@agendasaude.demo", "Demo2026!", "professional"),
            ("admin@agendasaude.demo", "Demo2026!", "admin"),
        ):
            with self.subTest(perfil=perfil):
                status, data, _ = self.request("POST", "/api/login", {"email": email, "password": senha})
                self.assertEqual((status, data["user"]["role"]), (200, perfil))


# ---------------------------------------------------------------------------
# Item 8 - cabeçalhos de segurança em todas as respostas
# ---------------------------------------------------------------------------
class SecurityHeadersTest(ApiServerTestCase):
    def assert_security_headers(self, response):
        for name, value in app.SECURITY_HEADERS.items():
            self.assertEqual(response.getheader(name), value, name)

    def test_cabecalhos_em_arquivos_estaticos_api_e_erros(self):
        token = self.login()
        casos = [
            ("GET", "/", None, None, 200),
            ("GET", "/app.js", None, None, 200),
            ("GET", "/styles.css", None, None, 200),
            ("GET", "/gestao.html", None, None, 200),
            ("GET", "/gestao.js", None, None, 200),
            ("GET", "/charts.js", None, None, 200),
            ("GET", "/api/manage/overview", None, None, 401),
            ("GET", "/arquivo-inexistente.txt", None, None, 404),
            ("GET", "/../backend/app.py", None, None, 403),  # path traversal bloqueado
            ("GET", "/api/health", None, None, 200),
            ("GET", "/api/rota-inexistente", None, None, 404),
            ("GET", "/api/me", None, None, 401),
            ("GET", "/api/me", None, token, 200),
            ("POST", "/api/login", {"email": "x@y.com", "password": "errada"}, None, 401),
            ("DELETE", "/api/appointments/abc", None, token, 400),
        ]
        for method, path, body, auth, esperado in casos:
            with self.subTest(method=method, path=path):
                status, _, response = self.request(method, path, body, auth)
                self.assertEqual(status, esperado)
                self.assert_security_headers(response)

    def test_cabecalho_nao_e_duplicado(self):
        _, _, response = self.request("GET", "/")
        csp = [v for k, v in response.getheaders() if k.lower() == "content-security-policy"]
        self.assertEqual(len(csp), 1)

    def test_frontend_nao_usa_recursos_bloqueados_pela_csp(self):
        from html.parser import HTMLParser

        class ScriptParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.scripts = []
                self.inline_scripts = []
                self.inside_script = False

            def handle_starttag(self, tag, attrs):
                if tag == "script":
                    self.scripts.append(dict(attrs).get("src"))
                    self.inside_script = True

            def handle_endtag(self, tag):
                if tag == "script":
                    self.inside_script = False

            def handle_data(self, data):
                if self.inside_script and data.strip():
                    self.inline_scripts.append(data)

        status, html, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        html = html.decode("utf-8")

        self.assertNotIn("<style", html)
        self.assertNotIn(" style=", html)
        self.assertNotIn(" onclick=", html)

        parser = ScriptParser()
        parser.feed(html)

        self.assertIn("/app.js", parser.scripts)
        self.assertFalse(parser.inline_scripts)

        for src in parser.scripts:
            self.assertIsNotNone(src)
            self.assertTrue(src.startswith("/"))
            self.assertFalse(src.startswith("//"))
            self.assertNotIn("\\", src)

            status, _, response = self.request("GET", src)
            self.assertEqual(status, 200)
            self.assert_security_headers(response)


if __name__ == "__main__":
    unittest.main()
