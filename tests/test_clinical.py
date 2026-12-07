"""Testes da área do profissional (backend/clinical.py): agenda semanal, validação e
regras do prontuário, migração segura de bancos antigos, contas profissionais e
autorização HTTP de /api/doctor/*."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import app  # noqa: E402
from backend import clinical, management  # noqa: E402

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "database" / "schema.sql"
TODAY = date(2026, 12, 9)  # quarta-feira; semana de 07/12 (seg) a 13/12 (dom)
DEMO_PASSWORD = "Demo2026!"


def fake_hash(_password):
    return "aa", "bb"


class ClinicalTestBase(unittest.TestCase):
    """Banco em memória com schema.sql + management.migrate (modelo unificado de perfis)."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.conn.execute(
            "INSERT INTO doctors (id, name, specialty, active) VALUES "
            "(1, 'Dra. Ana', 'Clínica Geral', 1), (2, 'Dr. Bruno', 'Cardiologia', 1)"
        )
        self.conn.execute(
            "INSERT INTO users (id, name, email, password_salt, password_hash) VALUES "
            "(1, 'Maria', 'maria@teste.com', 'aa', 'bb'), (2, 'João', 'joao@teste.com', 'cc', 'dd')"
        )
        self.conn.commit()
        # Cria users.role, doctors.user_id, status CONFIRMADA/REALIZADA e as contas demo
        # admin (id 3) e profissional (id 4, vinculada ao doctor 1).
        management.migrate(self.conn, fake_hash, app.AVAILABLE_TIMES)

    def _status(self, appointment_id):
        return self.conn.execute("SELECT status FROM appointments WHERE id = ?", (appointment_id,)).fetchone()[0]

    def tearDown(self):
        self.conn.close()

    def _agendar(self, data="2026-12-09", hora="08:00", doctor_id=1, user_id=1, status="AGENDADA"):
        cur = self.conn.execute(
            "INSERT INTO appointments (user_id, doctor_id, appointment_date, appointment_time, status) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, doctor_id, data, hora, status),
        )
        self.conn.commit()
        return cur.lastrowid

    def _finalizar(self, appointment_id, doctor_id=1, diagnosis="Gripe"):
        return clinical.save_record(
            self.conn, doctor_id, appointment_id,
            {"chief_complaint": "Febre", "diagnosis": diagnosis, "finalize": True}, today=TODAY,
        )


class WeekBoundsTest(unittest.TestCase):
    def test_domingo_volta_para_segunda_anterior(self):
        self.assertEqual(clinical.week_bounds(date(2026, 12, 13)), (date(2026, 12, 7), date(2026, 12, 13)))

    def test_segunda_e_o_proprio_inicio(self):
        self.assertEqual(clinical.week_bounds(date(2026, 12, 7)), (date(2026, 12, 7), date(2026, 12, 13)))

    def test_semana_que_cruza_o_ano(self):
        self.assertEqual(clinical.week_bounds(date(2027, 1, 1)), (date(2026, 12, 28), date(2027, 1, 3)))

    def test_parse_week_start(self):
        self.assertEqual(clinical.parse_week_start("2026-12-10"), date(2026, 12, 10))
        self.assertEqual(clinical.parse_week_start(None), date.today())
        with self.assertRaises(clinical.ValidationError):
            clinical.parse_week_start("10/12/2026")


class WeekAgendaTest(ClinicalTestBase):
    def test_sempre_sete_dias_mesmo_sem_consultas(self):
        agenda = clinical.build_week_agenda(self.conn, 1, TODAY)
        self.assertEqual(len(agenda["days"]), 7)
        self.assertEqual(agenda["week_start"], "2026-12-07")
        self.assertEqual(agenda["week_end"], "2026-12-13")
        self.assertEqual([d["date"] for d in agenda["days"]][-1], "2026-12-13")
        self.assertEqual(agenda["summary"], {"total": 0, "finalized": 0, "pending": 0})
        self.assertEqual(agenda["doctor"], {"id": 1, "name": "Dra. Ana", "specialty": "Clínica Geral"})

    def test_apenas_consultas_ativas_do_proprio_profissional_na_semana(self):
        tarde = self._agendar(hora="14:00")
        manha = self._agendar(hora="08:00", user_id=2)
        self._agendar(hora="09:00", status="CANCELADA")
        self._agendar(hora="10:00", doctor_id=2)
        self._agendar(data="2026-12-14")  # semana seguinte

        agenda = clinical.build_week_agenda(self.conn, 1, TODAY)
        quarta = agenda["days"][2]
        self.assertEqual(quarta["date"], "2026-12-09")
        self.assertEqual([a["id"] for a in quarta["appointments"]], [manha, tarde])
        item = quarta["appointments"][0]
        self.assertEqual(item["patient"], {"id": 2, "name": "João", "email": "joao@teste.com"})
        self.assertEqual(item["status"], "AGENDADA")
        self.assertEqual(item["record_status"], "PENDENTE")
        self.assertEqual(sum(len(d["appointments"]) for d in agenda["days"]), 2)

    def test_resumo_e_status_do_prontuario(self):
        finalizada = self._agendar(hora="08:00")
        rascunho = self._agendar(hora="09:00")
        self._agendar(data="2026-12-11", hora="10:00")
        self._finalizar(finalizada)
        clinical.save_record(self.conn, 1, rascunho, {"notes": "obs"}, today=TODAY)

        agenda = clinical.build_week_agenda(self.conn, 1, TODAY)
        status = {a["id"]: a["record_status"] for d in agenda["days"] for a in d["appointments"]}
        self.assertEqual(status[finalizada], "FINALIZADO")
        self.assertEqual(status[rascunho], "RASCUNHO")
        self.assertEqual(agenda["summary"], {"total": 3, "finalized": 1, "pending": 2})

    def test_inclui_confirmada_e_realizada_e_exclui_cancelada(self):
        agendada = self._agendar(hora="08:00")
        confirmada = self._agendar(hora="09:00", status="CONFIRMADA")
        realizada = self._agendar(hora="10:00", status="REALIZADA")
        self._agendar(hora="11:00", status="CANCELADA")

        agenda = clinical.build_week_agenda(self.conn, 1, TODAY)
        items = {a["id"]: a["status"] for d in agenda["days"] for a in d["appointments"]}
        self.assertEqual(items, {agendada: "AGENDADA", confirmada: "CONFIRMADA", realizada: "REALIZADA"})
        self.assertEqual(agenda["summary"]["total"], 3)


class PayloadValidationTest(unittest.TestCase):
    def test_normaliza_textos_e_numeros(self):
        fields, finalize = clinical.validate_record_payload({
            "chief_complaint": "  Dor de cabeça  ", "anamnesis": "   ", "blood_pressure": "130/85",
            "heart_rate": 78, "temperature": 37, "weight": 70.5, "height": 170, "extra": "ignorado",
        })
        self.assertFalse(finalize)
        self.assertEqual(fields["chief_complaint"], "Dor de cabeça")
        self.assertIsNone(fields["anamnesis"])
        self.assertIsNone(fields["diagnosis"])
        self.assertEqual(fields["temperature"], 37.0)
        self.assertEqual(fields["heart_rate"], 78)
        self.assertNotIn("extra", fields)

    def test_limites_das_faixas_sao_aceitos(self):
        for body in ({"heart_rate": 20}, {"heart_rate": 250}, {"temperature": 30}, {"temperature": 45},
                     {"weight": 0.5}, {"weight": 400}, {"height": 30}, {"height": 250}):
            with self.subTest(body=body):
                clinical.validate_record_payload(body)

    def test_valores_fora_da_faixa_sao_rejeitados(self):
        for body in ({"heart_rate": 19}, {"heart_rate": 251}, {"temperature": 29.9}, {"temperature": 45.1},
                     {"weight": 0.4}, {"weight": 401}, {"height": 29}, {"height": 251}):
            with self.subTest(body=body), self.assertRaises(clinical.ValidationError):
                clinical.validate_record_payload(body)

    def test_tipos_invalidos_sao_rejeitados(self):
        for body in ({"heart_rate": "80"}, {"heart_rate": 80.5}, {"height": True}, {"temperature": "37"},
                     {"diagnosis": 123}, {"notes": ["a"]}, {"finalize": "true"}, {"finalize": 1}):
            with self.subTest(body=body), self.assertRaises(clinical.ValidationError):
                clinical.validate_record_payload(body)

    def test_formato_da_pressao_arterial(self):
        self.assertEqual(clinical.validate_record_payload({"blood_pressure": " 120/80 "})[0]["blood_pressure"], "120/80")
        for valor in ("120x80", "1200/80", "12/8", "120/", "abc"):
            with self.subTest(valor=valor), self.assertRaises(clinical.ValidationError):
                clinical.validate_record_payload({"blood_pressure": valor})

    def test_tamanho_maximo_de_texto(self):
        clinical.validate_record_payload({"notes": "a" * 4000})
        with self.assertRaises(clinical.ValidationError):
            clinical.validate_record_payload({"notes": "a" * 4001})

    def test_finalize_padrao_e_explicito(self):
        self.assertFalse(clinical.validate_record_payload({"finalize": None})[1])
        self.assertTrue(clinical.validate_record_payload({"finalize": True})[1])


class RecordRulesTest(ClinicalTestBase):
    def test_bundle_sem_prontuario(self):
        appt = self._agendar()
        bundle = clinical.load_record_bundle(self.conn, 1, appt, today=TODAY)
        self.assertIsNone(bundle["record"])
        self.assertTrue(bundle["editable"])
        self.assertEqual(bundle["history"], [])
        self.assertEqual(bundle["appointment"]["doctor"]["id"], 1)
        self.assertEqual(bundle["appointment"]["patient"]["email"], "maria@teste.com")

    def test_rascunho_depois_finaliza(self):
        appt = self._agendar()
        bundle = clinical.save_record(
            self.conn, 1, appt, {"chief_complaint": "Tosse", "heart_rate": 80}, today=TODAY
        )
        self.assertEqual(bundle["record"]["status"], "RASCUNHO")
        self.assertIsNone(bundle["record"]["finalized_at"])
        self.assertTrue(bundle["editable"])

        bundle = clinical.save_record(
            self.conn, 1, appt, {"chief_complaint": "Tosse", "diagnosis": "Resfriado", "finalize": True}, today=TODAY
        )
        record = bundle["record"]
        self.assertEqual(record["status"], "FINALIZADO")
        self.assertIsNotNone(record["finalized_at"])
        self.assertIsNone(record["heart_rate"])  # PUT substitui todos os campos
        self.assertFalse(bundle["editable"])
        self.assertEqual(bundle["appointment"]["status"], "REALIZADA")
        count = self.conn.execute("SELECT COUNT(*) FROM clinical_records").fetchone()[0]
        self.assertEqual(count, 1)

    def test_rascunho_nao_altera_status_da_consulta(self):
        appt = self._agendar(status="CONFIRMADA")
        clinical.save_record(self.conn, 1, appt, {"notes": "obs"}, today=TODAY)
        self.assertEqual(self._status(appt), "CONFIRMADA")

    def test_finalizar_marca_consulta_como_realizada(self):
        for status in ("AGENDADA", "CONFIRMADA", "REALIZADA"):
            with self.subTest(status=status):
                appt = self._agendar(hora={"AGENDADA": "08:00", "CONFIRMADA": "09:00", "REALIZADA": "10:00"}[status],
                                     status=status)
                self.assertTrue(clinical.load_record_bundle(self.conn, 1, appt, today=TODAY)["editable"])
                bundle = self._finalizar(appt)
                self.assertEqual(self._status(appt), "REALIZADA")
                self.assertEqual(bundle["appointment"]["status"], "REALIZADA")
                self.assertEqual(bundle["record"]["status"], "FINALIZADO")

    def test_finalizacao_invalida_nao_altera_status(self):
        appt = self._agendar()
        with self.assertRaises(clinical.ValidationError):
            clinical.save_record(self.conn, 1, appt, {"chief_complaint": "x", "finalize": True}, today=TODAY)
        self.assertEqual(self._status(appt), "AGENDADA")

    def test_finalizar_sem_campos_obrigatorios(self):
        appt = self._agendar()
        for body in ({"chief_complaint": "Tosse", "finalize": True}, {"diagnosis": "Gripe", "finalize": True}):
            with self.subTest(body=body), self.assertRaises(clinical.ValidationError):
                clinical.save_record(self.conn, 1, appt, body, today=TODAY)
        self.assertIsNone(clinical.load_record_bundle(self.conn, 1, appt, today=TODAY)["record"])

    def test_editar_apos_finalizar_gera_conflito(self):
        appt = self._agendar()
        self._finalizar(appt)
        with self.assertRaises(clinical.Conflict):
            clinical.save_record(self.conn, 1, appt, {"notes": "alteração"}, today=TODAY)

    def test_consulta_futura_gera_conflito(self):
        appt = self._agendar(data="2026-12-10")
        self.assertFalse(clinical.load_record_bundle(self.conn, 1, appt, today=TODAY)["editable"])
        with self.assertRaises(clinical.Conflict):
            clinical.save_record(self.conn, 1, appt, {"notes": "x"}, today=TODAY)

    def test_consulta_cancelada_gera_conflito(self):
        appt = self._agendar(status="CANCELADA")
        self.assertFalse(clinical.load_record_bundle(self.conn, 1, appt, today=TODAY)["editable"])
        with self.assertRaisesRegex(clinical.Conflict, "cancelada"):
            clinical.save_record(self.conn, 1, appt, {"notes": "x"}, today=TODAY)
        with self.assertRaises(clinical.Conflict):
            self._finalizar(appt)
        self.assertEqual(self._status(appt), "CANCELADA")

    def test_consulta_de_outro_profissional_nao_encontrada(self):
        appt = self._agendar(doctor_id=1)
        with self.assertRaises(clinical.NotFound):
            clinical.load_record_bundle(self.conn, 2, appt, today=TODAY)
        with self.assertRaises(clinical.NotFound):
            clinical.save_record(self.conn, 2, appt, {"notes": "x"}, today=TODAY)
        with self.assertRaises(clinical.NotFound):
            clinical.load_record_bundle(self.conn, 1, 9999, today=TODAY)

    def test_historico_exclui_atual_e_somente_finalizados(self):
        antiga = self._agendar(data="2026-12-01", hora="08:00", doctor_id=2)
        recente = self._agendar(data="2026-12-08", hora="08:00")
        rascunho = self._agendar(data="2026-12-08", hora="09:00")
        de_outro_paciente = self._agendar(data="2026-12-08", hora="10:00", user_id=2)
        atual = self._agendar(data="2026-12-09", hora="08:00")
        self._finalizar(antiga, doctor_id=2, diagnosis="Antiga")
        self._finalizar(recente, diagnosis="Recente")
        self._finalizar(de_outro_paciente)
        clinical.save_record(self.conn, 1, rascunho, {"notes": "rascunho"}, today=TODAY)
        self._finalizar(atual)

        history = clinical.load_record_bundle(self.conn, 1, atual, today=TODAY)["history"]
        self.assertEqual([h["appointment_id"] for h in history], [recente, antiga])
        self.assertEqual(history[1]["doctor"]["id"], 2)
        self.assertEqual(history[0]["diagnosis"], "Recente")
        self.assertIsNotNone(history[0]["finalized_at"])

    def test_historico_limitado_a_dez(self):
        for dia in range(1, 13):
            appt = self._agendar(data=f"2026-11-{dia:02d}")
            self._finalizar(appt)
        atual = self._agendar()
        history = clinical.load_record_bundle(self.conn, 1, atual, today=TODAY)["history"]
        self.assertEqual(len(history), 10)
        self.assertEqual(history[0]["appointment_date"], "2026-11-12")

    def test_has_finalized_record(self):
        appt = self._agendar()
        self.assertFalse(clinical.has_finalized_record(self.conn, appt, 1))
        self._finalizar(appt)
        self.assertTrue(clinical.has_finalized_record(self.conn, appt, 1))
        self.assertFalse(clinical.has_finalized_record(self.conn, appt, 2))


LEGACY_SCHEMA = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    password_salt TEXT NOT NULL, password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE doctors (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, specialty TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, doctor_id INTEGER NOT NULL,
    appointment_date TEXT NOT NULL, appointment_time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'AGENDADA' CHECK (status IN ('AGENDADA', 'CANCELADA')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id), FOREIGN KEY (doctor_id) REFERENCES doctors(id)
);
INSERT INTO users (id, name, email, password_salt, password_hash) VALUES (7, 'Legado', 'legado@teste.com', 'aa', 'bb');
INSERT INTO doctors (id, name, specialty) VALUES (1, 'Dra. Ana Martins', 'Clínica Geral');
INSERT INTO appointments (user_id, doctor_id, appointment_date, appointment_time) VALUES (7, 1, '2026-01-10', '08:00');
"""

# Banco da branch do prontuário antes da unificação: appointments v1 + clinical_records com dados.
LEGACY_CLINICAL_ROWS = """
INSERT INTO appointments (user_id, doctor_id, appointment_date, appointment_time) VALUES (7, 1, '2026-01-11', '09:00');
INSERT INTO clinical_records (appointment_id, doctor_id, patient_id, status, chief_complaint, diagnosis, finalized_at)
VALUES (1, 1, 7, 'FINALIZADO', 'Febre', 'Gripe', '2026-01-10 08:30:00'),
       (2, 1, 7, 'RASCUNHO', 'Tosse', NULL, NULL);
"""

PROFESSIONAL_EMAILS = {
    1: "profissional@agendasaude.demo",
    2: "beatriz.oliveira@agendasaude.demo",
    3: "carlos.souza@agendasaude.demo",
    4: "fernanda.lima@agendasaude.demo",
    5: "rafael.santos@agendasaude.demo",
}


class InitializeDatabaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "sub" / "agendasaude.db"
        patcher = mock.patch.object(app, "DB_PATH", self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _query(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def _links(self):
        return {
            row["doctor_id"]: row["email"]
            for row in self._query(
                "SELECT d.id AS doctor_id, u.email FROM doctors d JOIN users u ON u.id = d.user_id "
                "WHERE u.role = 'professional' ORDER BY d.id")
        }

    def _create_legacy(self, extra_sql=""):
        self.db_path.parent.mkdir(parents=True)
        conn = sqlite3.connect(self.db_path)
        conn.executescript(LEGACY_SCHEMA)
        if extra_sql:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))  # cria clinical_records (v1)
            conn.executescript(extra_sql)
        conn.close()

    def test_semeia_contas_profissionais_vinculadas_de_forma_idempotente(self):
        app.initialize_database()
        self.assertEqual(self._links(), PROFESSIONAL_EMAILS)
        users_before = self._query("SELECT COUNT(*) AS n FROM users")[0]["n"]

        app.initialize_database()

        self.assertEqual(self._links(), PROFESSIONAL_EMAILS)
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM users")[0]["n"], users_before)
        self.assertFalse(self._query("SELECT 1 FROM users WHERE email = 'ana.martins@agendasaude.demo'"))
        beatriz = self._query("SELECT name, role, password_salt, password_hash FROM users "
                              "WHERE email = 'beatriz.oliveira@agendasaude.demo'")[0]
        self.assertEqual((beatriz["name"], beatriz["role"]), ("Dra. Beatriz Oliveira", "professional"))
        self.assertTrue(app.verify_password(DEMO_PASSWORD, beatriz["password_salt"], beatriz["password_hash"]))
        maria = self._query("SELECT role FROM users WHERE email = 'maria@agendasaude.demo'")[0]
        self.assertEqual(maria["role"], "patient")
        self.assertEqual(self._query("PRAGMA foreign_key_check"), [])

    def test_ana_martins_criada_se_doctor_1_continuar_sem_vinculo(self):
        app.initialize_database()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("UPDATE doctors SET user_id = NULL WHERE id = 1")
            conn.commit()
            app.seed_professional_accounts(conn)
        finally:
            conn.close()
        self.assertEqual(self._links()[1], "ana.martins@agendasaude.demo")

    def test_migra_banco_legado_sem_perder_dados(self):
        self._create_legacy()

        app.initialize_database()
        app.initialize_database()

        columns = {row["name"] for row in self._query("PRAGMA table_info(users)")}
        self.assertIn("role", columns)
        self.assertNotIn("doctor_id", columns)
        legado = self._query("SELECT name, role FROM users WHERE id = 7")[0]
        self.assertEqual((legado["name"], legado["role"]), ("Legado", "patient"))
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM appointments")[0]["n"], 1)
        self.assertEqual(self._links(), PROFESSIONAL_EMAILS)
        self.assertTrue(self._query("SELECT 1 FROM sqlite_master WHERE name = 'clinical_records'"))

    def test_migra_banco_com_prontuarios_preservando_fk(self):
        self._create_legacy(LEGACY_CLINICAL_ROWS)

        app.initialize_database()

        appointments_sql = self._query("SELECT sql FROM sqlite_master WHERE name = 'appointments'")[0]["sql"]
        self.assertIn("REALIZADA", appointments_sql)
        self.assertFalse(self._query("SELECT 1 FROM sqlite_master WHERE name LIKE 'appointments_%' AND type = 'table'"))
        fks = {row["from"]: row["table"] for row in self._query("PRAGMA foreign_key_list(clinical_records)")}
        self.assertEqual(fks["appointment_id"], "appointments")
        self.assertEqual(self._query("PRAGMA foreign_key_check"), [])
        records = self._query("SELECT appointment_id, status, diagnosis FROM clinical_records ORDER BY appointment_id")
        self.assertEqual([tuple(r) for r in records], [(1, "FINALIZADO", "Gripe"), (2, "RASCUNHO", None)])
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM appointments")[0]["n"], 2)
        indexes = {row["name"] for row in self._query("PRAGMA index_list(appointments)")}
        self.assertTrue({"idx_appointments_doctor_date", "idx_appointments_user",
                         "uq_appointments_active_slot"} <= indexes)

        # O banco migrado continua aceitando prontuário e o novo status.
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            bundle = clinical.save_record(
                conn, 1, 2, {"chief_complaint": "Tosse", "diagnosis": "Resfriado", "finalize": True},
                today=date(2026, 1, 11),
            )
        finally:
            conn.close()
        self.assertEqual(bundle["appointment"]["status"], "REALIZADA")
        self.assertEqual(bundle["history"][0]["appointment_id"], 1)

    def test_converte_banco_da_branch_do_prontuario(self):
        """Banco criado pela feature/prontuario-profissional (role PACIENTE/MEDICO + users.doctor_id)."""
        self._create_legacy(LEGACY_CLINICAL_ROWS)
        conn = sqlite3.connect(self.db_path)
        conn.executescript("""
            ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'PACIENTE' CHECK (role IN ('PACIENTE', 'MEDICO'));
            ALTER TABLE users ADD COLUMN doctor_id INTEGER REFERENCES doctors(id);
            CREATE UNIQUE INDEX uq_users_doctor ON users (doctor_id) WHERE doctor_id IS NOT NULL;
            INSERT INTO users (name, email, password_salt, password_hash, role, doctor_id)
            VALUES ('Dra. Ana Martins', 'ana.martins@agendasaude.demo', 'aa', 'bb', 'MEDICO', 1);
        """)
        conn.close()

        app.initialize_database()
        app.initialize_database()

        columns = [row["name"] for row in self._query("PRAGMA table_info(users)")]
        self.assertNotIn("doctor_id", columns)
        self.assertEqual(self._query("SELECT role FROM users WHERE id = 7")[0]["role"], "patient")
        self.assertFalse(self._query("SELECT 1 FROM users WHERE email = 'ana.martins@agendasaude.demo'"))
        self.assertEqual(self._links(), PROFESSIONAL_EMAILS)
        self.assertEqual(self._query("PRAGMA foreign_key_check"), [])
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM clinical_records")[0]["n"], 2)
        fks = {row["from"]: row["table"] for row in self._query("PRAGMA foreign_key_list(clinical_records)")}
        self.assertEqual((fks["appointment_id"], fks["patient_id"]), ("appointments", "users"))

    def test_user_profile_inclui_perfil_e_profissional(self):
        app.initialize_database()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            def uid(email):
                return conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0]
            profissional = app.user_profile(conn, uid("profissional@agendasaude.demo"))
            admin = app.user_profile(conn, uid("admin@agendasaude.demo"))
            maria = app.user_profile(conn, uid("maria@agendasaude.demo"), include_created_at=True)
        finally:
            conn.close()
        self.assertEqual(profissional["role"], "professional")
        self.assertEqual(profissional["doctor"], {"id": 1, "name": "Dra. Ana Martins", "specialty": "Clínica Geral"})
        self.assertNotIn("created_at", profissional)
        self.assertEqual((admin["role"], admin["doctor"]), ("admin", None))
        self.assertEqual(maria["role"], "patient")
        self.assertIsNone(maria["doctor"])
        self.assertIn("created_at", maria)


class DoctorRoutesHttpTest(unittest.TestCase):
    """Autorização de /api/doctor/* no servidor real (porta efêmera, banco temporário)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_db = app.DB_PATH
        app.DB_PATH = Path(cls.tmp.name) / "http.db"
        app.initialize_database()
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.AgendaSaudeHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        app.DB_PATH = cls.old_db
        app.SESSIONS.clear()
        cls.tmp.cleanup()

    def call(self, path, body=None, token=None, method=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = Request(f"http://127.0.0.1:{self.server.server_port}{path}",
                      data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.load(resp)
        except HTTPError as exc:
            return exc.code, json.load(exc)

    def login(self, email, password=DEMO_PASSWORD):
        status, payload = self.call("/api/login", {"email": email, "password": password})
        self.assertEqual(status, 200, payload)
        return payload

    def test_admin_e_paciente_recebem_403_e_sem_sessao_401(self):
        admin = self.login("admin@agendasaude.demo")
        self.assertEqual((admin["user"]["role"], admin["user"]["doctor"]), ("admin", None))
        patient = self.login("maria@agendasaude.demo", "123456")["token"]
        for token in (admin["token"], patient):
            status, payload = self.call("/api/doctor/agenda", token=token)
            self.assertEqual((status, payload), (403, {"error": "Acesso restrito a profissionais."}))
            self.assertEqual(self.call("/api/doctor/appointments/1/record", token=token)[0], 403)
        self.assertEqual(self.call("/api/doctor/agenda")[0], 401)
        self.assertEqual(self.call("/api/manage/overview", token=admin["token"])[0], 200)

    def test_profissional_acessa_agenda_e_me(self):
        login = self.login("profissional@agendasaude.demo")
        self.assertEqual(login["user"]["role"], "professional")
        self.assertEqual(login["user"]["doctor"]["id"], 1)
        status, agenda = self.call("/api/doctor/agenda", token=login["token"])
        self.assertEqual(status, 200)
        self.assertEqual(agenda["doctor"]["id"], 1)
        status, me = self.call("/api/me", token=login["token"])
        self.assertEqual((status, me["user"]["doctor"]["id"]), (200, 1))
        self.assertIn("created_at", me["user"])

    def test_rota_api_desconhecida_devolve_json_404(self):
        self.assertEqual(self.call("/api/nao-existe"), (404, {"error": "Rota não encontrada."}))
        self.assertEqual(self.call("/api/nao-existe", {}, method="POST")[0], 404)

    def test_cadastro_devolve_paciente_sem_profissional(self):
        status, payload = self.call("/api/register", {"name": "Novo Paciente", "email": "novo@teste.com",
                                                      "password": "segredo1"})
        self.assertEqual(status, 201)
        self.assertEqual((payload["user"]["role"], payload["user"]["doctor"]), ("patient", None))


class DbPathEnvTest(unittest.TestCase):
    def test_agenda_db_path_e_respeitado(self):
        import importlib

        with tempfile.TemporaryDirectory() as tmp:
            destino = str(Path(tmp) / "x.db")
            with mock.patch.dict(os.environ, {"AGENDA_DB_PATH": destino}):
                recarregado = importlib.reload(app)
                self.assertEqual(recarregado.DB_PATH, Path(destino))
        importlib.reload(app)


if __name__ == "__main__":
    unittest.main()
