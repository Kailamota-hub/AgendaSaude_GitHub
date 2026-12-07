#!/usr/bin/env python3
"""AgendaSaúde - API e servidor web da prova de conceito.

Executa somente com bibliotecas nativas do Python 3.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime
from functools import lru_cache
import time
try:
    from . import clinical
    from .management import migrate, management_get, management_post, allowed_times
except ImportError:
    # Executado como script (python backend/app.py) ou importado como módulo "app".
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    from backend import clinical
    from backend.management import migrate, management_get, management_post, allowed_times
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
DATABASE_DIR = ROOT_DIR / "database"
DB_PATH = Path(os.environ.get("AGENDA_DB_PATH") or DATABASE_DIR / "agendasaude.db")
SCHEMA_PATH = DATABASE_DIR / "schema.sql"
SEED_PATH = DATABASE_DIR / "seed.sql"
HOST = os.environ.get("AGENDA_HOST", "127.0.0.1")
PORT = int(os.environ.get("AGENDA_PORT", "8000"))

# Sessões em memória: adequadas apenas para esta prova de conceito.
SESSIONS: dict[str, tuple[int, float]] = {}
AVAILABLE_TIMES = ["08:00", "09:00", "10:00", "11:00", "13:00", "14:00", "15:00", "16:00"]
SESSION_TTL_SECONDS = 28800
# Contas profissionais de demonstração (senha Demo2026!) criadas para cada doctors.id
# ainda sem vínculo. O doctor 1 normalmente já fica com profissional@agendasaude.demo
# (management.migrate), então ana.martins só é criada se ele continuar sem conta.
DEMO_PROFESSIONAL_PASSWORD = "Demo2026!"
DEMO_PROFESSIONAL_EMAILS = {
    1: "ana.martins@agendasaude.demo",
    2: "beatriz.oliveira@agendasaude.demo",
    3: "carlos.souza@agendasaude.demo",
    4: "fernanda.lima@agendasaude.demo",
    5: "rafael.santos@agendasaude.demo",
}
DOCTOR_RECORD_ROUTE = re.compile(r"^/api/doctor/appointments/([^/]+)/record$")
CLINICAL_ERROR_STATUS = {
    clinical.ValidationError: HTTPStatus.BAD_REQUEST,
    clinical.NotFound: HTTPStatus.NOT_FOUND,
    clinical.Conflict: HTTPStatus.CONFLICT,
}


class _ClosingConnection(sqlite3.Connection):
    """``with db_connection() as conn`` confirma/desfaz a transação e também fecha a conexão
    (o gerenciador padrão do sqlite3 não fecha, o que mantém o arquivo travado no Windows)."""

    def __exit__(self, *exc_info):
        try:
            return super().__exit__(*exc_info)
        finally:
            self.close()

# Limites de entrada: evitam corpos gigantes e senhas enormes (o PBKDF2 é
# propositalmente custoso, então uma senha de vários MB consumiria muita CPU).
MAX_BODY_BYTES = 64 * 1024
MAX_NAME_LENGTH = 120
MAX_EMAIL_LENGTH = 254
MAX_PASSWORD_LENGTH = 128

# Mesmo critério do <input type="email"> do HTML, exigindo ao menos um ponto
# no domínio (ex.: nome@dominio.com).
_EMAIL_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
EMAIL_PATTERN = re.compile(
    r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@" + _EMAIL_LABEL + r"(?:\." + _EMAIL_LABEL + r")+",
    re.IGNORECASE,
)

# Cabeçalhos de segurança enviados em todas as respostas (API e arquivos estáticos).
# Scripts só do próprio servidor; estilos inline são permitidos porque os
# gráficos do painel de gestão (charts.js) definem largura/cor via style="".
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
}


class RequestBodyError(ValueError):
    """Erro de leitura do corpo da requisição, com o status HTTP adequado."""

    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        super().__init__(message)
        self.status = status


def current_datetime() -> datetime:
    """Data e hora locais do servidor (isolado em função para facilitar testes)."""
    return datetime.now()


def db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, factory=_ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def password_hash(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, expected_hash: str) -> bool:
    _, actual_hash = password_hash(password, salt_hex)
    return hmac.compare_digest(actual_hash, expected_hash)


@lru_cache(maxsize=1)
def dummy_credentials() -> tuple[str, str]:
    """Salt e hash de uma senha aleatória, usados quando o e-mail não existe.

    Assim o login sempre calcula um hash e o tempo de resposta não revela se o
    e-mail está cadastrado.
    """
    return password_hash(secrets.token_hex(16))


def valid_email(email: str) -> bool:
    return len(email) <= MAX_EMAIL_LENGTH and EMAIL_PATTERN.fullmatch(email) is not None


def open_times_for(selected_date: str) -> list[str]:
    """Horários da grade ainda não passados na data informada (AAAA-MM-DD)."""
    now = current_datetime()
    if selected_date != now.date().isoformat():
        return list(AVAILABLE_TIMES)
    current_time = now.strftime("%H:%M")
    return [slot for slot in AVAILABLE_TIMES if slot > current_time]


def seed_professional_accounts(conn: sqlite3.Connection) -> None:
    """Cria conta 'professional' para cada profissional ainda sem vínculo (idempotente).

    Depende das colunas users.role e doctors.user_id criadas por management.migrate.
    """
    unlinked = conn.execute(
        "SELECT id, name FROM doctors WHERE user_id IS NULL ORDER BY id"
    ).fetchall()
    for doctor in unlinked:
        email = DEMO_PROFESSIONAL_EMAILS.get(doctor["id"])
        if not email or conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            continue
        salt, hashed = password_hash(DEMO_PROFESSIONAL_PASSWORD)
        cur = conn.execute(
            """INSERT INTO users (name, email, password_salt, password_hash, role)
               VALUES (?, ?, ?, ?, 'professional')""",
            (doctor["name"], email, salt, hashed),
        )
        conn.execute(
            "UPDATE doctors SET user_id = ? WHERE id = ? AND user_id IS NULL",
            (cur.lastrowid, doctor["id"]),
        )
    conn.commit()


def initialize_database() -> None:
    """schema.sql → seed.sql/paciente demo → management.migrate → contas profissionais."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(db_connection()) as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executescript(SEED_PATH.read_text(encoding="utf-8"))
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", ("maria@agendasaude.demo",)
        ).fetchone()
        if not existing:
            salt, hashed = password_hash("123456")
            conn.execute(
                "INSERT INTO users (name, email, password_salt, password_hash) VALUES (?, ?, ?, ?)",
                ("Maria Aparecida Santos", "maria@agendasaude.demo", salt, hashed),
            )
        conn.commit()
        migrate(conn, password_hash, AVAILABLE_TIMES)
        seed_professional_accounts(conn)


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def user_profile(conn: sqlite3.Connection, user_id: int, include_created_at: bool = False) -> dict | None:
    """Usuário no formato do contrato: {id, name, email, role, doctor|null}."""
    row = conn.execute(
        """SELECT u.id, u.name, u.email, u.role, u.created_at,
                  d.id AS doctor_id, d.name AS doctor_name, d.specialty
           FROM users u
           LEFT JOIN doctors d ON d.user_id = u.id
           WHERE u.id = ?""",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    profile = {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "doctor": (
            {"id": row["doctor_id"], "name": row["doctor_name"], "specialty": row["specialty"]}
            if row["role"] == "professional" and row["doctor_id"] is not None
            else None
        ),
    }
    if include_created_at:
        profile["created_at"] = row["created_at"]
    return profile


class AgendaSaudeHandler(BaseHTTPRequestHandler):
    server_version = "AgendaSaudePOC/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {self.client_address[0]} - {fmt % args}")

    def end_headers(self) -> None:
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def _send_json(self, payload: dict | list, status: int = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._send_json({"error": message}, status)

    def _read_json(self) -> dict:
        raw_length = (self.headers.get("Content-Length") or "").strip()
        if not raw_length:
            return {}
        if not (raw_length.isascii() and raw_length.isdigit()):
            raise RequestBodyError("Cabeçalho Content-Length inválido.")
        content_length = int(raw_length)
        if content_length == 0:
            return {}
        if content_length > MAX_BODY_BYTES:
            raise RequestBodyError(
                "Corpo da requisição muito grande.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            )
        raw = self.rfile.read(content_length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RequestBodyError("JSON inválido.") from exc
        if not isinstance(data, dict):
            raise RequestBodyError("O corpo da requisição deve ser um objeto JSON.")
        return data

    def _send_body_error(self, exc: RequestBodyError) -> None:
        # O corpo pode não ter sido lido; encerra a conexão para não reaproveitá-la.
        self.close_connection = True
        self._send_error_json(str(exc), exc.status)

    def _current_user_id(self) -> int | None:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        session = SESSIONS.get(auth.removeprefix("Bearer ").strip())
        return session[0] if session and session[1] > time.time() else None

    def _require_user(self) -> int | None:
        user_id = self._current_user_id()
        if user_id is None:
            self._send_error_json("Autenticação necessária.", HTTPStatus.UNAUTHORIZED)
        return user_id

    def _require_patient(self) -> int | None:
        uid = self._require_user()
        if uid is None:
            return None
        with closing(db_connection()) as conn:
            row = conn.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
        if not row or row[0] != "patient":
            self._send_error_json("Área exclusiva do paciente.", 403)
            return None
        return uid

    def _require_professional(self) -> int | None:
        """Retorna o doctors.id vinculado ao profissional autenticado ou responde 401/403.

        Admin também recebe 403: o prontuário não faz parte da gestão (LGPD).
        """
        user_id = self._require_user()
        if user_id is None:
            return None
        with closing(db_connection()) as conn:
            row = conn.execute(
                """SELECT u.role, d.id AS doctor_id
                   FROM users u LEFT JOIN doctors d ON d.user_id = u.id
                   WHERE u.id = ?""",
                (user_id,),
            ).fetchone()
        if not row or row["role"] != "professional" or row["doctor_id"] is None:
            self._send_error_json("Acesso restrito a profissionais.", HTTPStatus.FORBIDDEN)
            return None
        return int(row["doctor_id"])

    def _doctor_agenda(self, query: dict) -> None:
        doctor_id = self._require_professional()
        if doctor_id is None:
            return
        try:
            reference = clinical.parse_week_start(query.get("start", [None])[0])
            with closing(db_connection()) as conn:
                agenda = clinical.build_week_agenda(conn, doctor_id, reference)
        except clinical.ClinicalError as exc:
            self._send_clinical_error(exc)
            return
        self._send_json(agenda)

    def _doctor_record(self, raw_id: str, method: str) -> None:
        doctor_id = self._require_professional()
        if doctor_id is None:
            return
        appointment_id = self._parse_positive_int(raw_id)
        if not appointment_id:
            self._send_error_json("Identificador de consulta inválido.")
            return
        try:
            if method == "PUT":
                body = self._read_json()
                with closing(db_connection()) as conn:
                    bundle = clinical.save_record(conn, doctor_id, appointment_id, body)
            else:
                with closing(db_connection()) as conn:
                    bundle = clinical.load_record_bundle(conn, doctor_id, appointment_id)
        except RequestBodyError as exc:
            self._send_body_error(exc)
            return
        except clinical.ClinicalError as exc:
            self._send_clinical_error(exc)
            return
        except ValueError as exc:
            self._send_error_json(str(exc))
            return
        self._send_json(bundle)

    def _send_clinical_error(self, exc: clinical.ClinicalError) -> None:
        status = CLINICAL_ERROR_STATUS.get(type(exc), HTTPStatus.BAD_REQUEST)
        self._send_error_json(str(exc), status)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path.startswith("/api/manage/"):
            management_get(self, path, query, db_connection)
            return

        if path == "/api/health":
            self._send_json({"status": "ok", "service": "AgendaSaúde"})
            return

        if path == "/api/me":
            user_id = self._require_user()
            if user_id is None:
                return
            with closing(db_connection()) as conn:
                user = user_profile(conn, user_id, include_created_at=True)
            self._send_json({"user": user})
            return

        if path == "/api/doctor/agenda":
            self._doctor_agenda(query)
            return

        record_match = DOCTOR_RECORD_ROUTE.match(path)
        if record_match:
            self._doctor_record(record_match.group(1), "GET")
            return

        if path == "/api/doctors":
            with db_connection() as conn:
                rows = conn.execute(
                    "SELECT id, name, specialty FROM doctors WHERE active = 1 ORDER BY specialty, name"
                ).fetchall()
            self._send_json({"doctors": [dict(row) for row in rows]})
            return

        if path == "/api/slots":
            doctor_id = self._parse_positive_int(query.get("doctor_id", [""])[0])
            selected_date = query.get("date", [""])[0]
            if not doctor_id or not self._valid_date(selected_date):
                self._send_error_json("Informe doctor_id e date no formato AAAA-MM-DD.")
                return
            with db_connection() as conn:
                doctor = conn.execute(
                    "SELECT id FROM doctors WHERE id = ? AND active = 1", (doctor_id,)
                ).fetchone()
                if not doctor:
                    self._send_error_json("Profissional não encontrado.", HTTPStatus.NOT_FOUND)
                    return
                booked = {
                    row["appointment_time"]
                    for row in conn.execute(
                        """SELECT appointment_time FROM appointments
                           WHERE doctor_id = ? AND appointment_date = ? AND status IN ('AGENDADA','CONFIRMADA','REALIZADA')""",
                        (doctor_id, selected_date),
                    ).fetchall()
                }
                # Disponibilidade do profissional, sem os horários que já passaram hoje.
                open_now = open_times_for(selected_date)
                available = [slot for slot in allowed_times(conn, doctor_id, selected_date) if slot in open_now]
            slots = [slot for slot in available if slot not in booked]
            self._send_json({"date": selected_date, "doctor_id": doctor_id, "slots": slots})
            return

        if path == "/api/appointments":
            user_id = self._require_patient()
            if user_id is None:
                return
            with db_connection() as conn:
                rows = conn.execute(
                    """SELECT a.id, a.appointment_date, a.appointment_time, a.status,
                              a.created_at, a.updated_at,
                              d.id AS doctor_id, d.name AS doctor_name, d.specialty
                       FROM appointments a
                       JOIN doctors d ON d.id = a.doctor_id
                       WHERE a.user_id = ?
                       ORDER BY a.appointment_date DESC, a.appointment_time DESC, a.id DESC""",
                    (user_id,),
                ).fetchall()
            self._send_json({"appointments": [dict(row) for row in rows]})
            return

        if path.startswith("/api/"):
            self._send_error_json("Rota não encontrada.", HTTPStatus.NOT_FOUND)
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
        except RequestBodyError as exc:
            self._send_body_error(exc)
            return

        if path.startswith("/api/manage/"):
            management_post(self, path, body, db_connection, AVAILABLE_TIMES)
            return
        if path == "/api/register":
            self._register(body)
            return
        if path == "/api/login":
            self._login(body)
            return
        if path == "/api/logout":
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                SESSIONS.pop(auth.removeprefix("Bearer ").strip(), None)
            self._send_json({"message": "Sessão encerrada."})
            return
        if path == "/api/appointments":
            user_id = self._require_patient()
            if user_id is None:
                return
            self._create_appointment(user_id, body)
            return

        self._send_error_json("Rota não encontrada.", HTTPStatus.NOT_FOUND)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        record_match = DOCTOR_RECORD_ROUTE.match(parsed.path)
        if record_match:
            self._doctor_record(record_match.group(1), "PUT")
            return
        if not parsed.path.startswith("/api/appointments/"):
            self._send_error_json("Rota não encontrada.", HTTPStatus.NOT_FOUND)
            return
        user_id = self._require_patient()
        if user_id is None:
            return
        appointment_id = self._parse_positive_int(parsed.path.rsplit("/", 1)[-1])
        if not appointment_id:
            self._send_error_json("Identificador de consulta inválido.")
            return
        try:
            body = self._read_json()
        except RequestBodyError as exc:
            self._send_body_error(exc)
            return
        self._reschedule_appointment(user_id, appointment_id, body)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/appointments/"):
            self._send_error_json("Rota não encontrada.", HTTPStatus.NOT_FOUND)
            return
        user_id = self._require_patient()
        if user_id is None:
            return
        appointment_id = self._parse_positive_int(parsed.path.rsplit("/", 1)[-1])
        if not appointment_id:
            self._send_error_json("Identificador de consulta inválido.")
            return
        with db_connection() as conn:
            if clinical.has_finalized_record(conn, appointment_id, user_id):
                self._send_error_json("Consulta já realizada não pode ser cancelada.", HTTPStatus.CONFLICT)
                return
            cur = conn.execute(
                """UPDATE appointments
                   SET status = 'CANCELADA', updated_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND user_id = ? AND status IN ('AGENDADA','CONFIRMADA')""",
                (appointment_id, user_id),
            )
            conn.commit()
            cancelled = cur.rowcount
        if cancelled == 0:
            self._send_error_json("Consulta ativa não encontrada.", HTTPStatus.NOT_FOUND)
            return
        self._send_json({"message": "Consulta cancelada com sucesso."})

    def _register(self, body: dict) -> None:
        name = str(body.get("name", "")).strip()
        email = str(body.get("email", "")).strip().lower()
        password = str(body.get("password", ""))
        if len(name) < 3:
            self._send_error_json("Informe um nome válido.")
            return
        if len(name) > MAX_NAME_LENGTH:
            self._send_error_json(f"O nome deve ter no máximo {MAX_NAME_LENGTH} caracteres.")
            return
        if not valid_email(email):
            self._send_error_json("Informe um e-mail válido.")
            return
        if len(password) < 6:
            self._send_error_json("A senha deve ter pelo menos 6 caracteres.")
            return
        if len(password) > MAX_PASSWORD_LENGTH:
            self._send_error_json(f"A senha deve ter no máximo {MAX_PASSWORD_LENGTH} caracteres.")
            return
        salt, hashed = password_hash(password)
        try:
            with db_connection() as conn:
                cur = conn.execute(
                    """INSERT INTO users (name, email, password_salt, password_hash, role)
                       VALUES (?, ?, ?, ?, 'patient')""",
                    (name, email, salt, hashed),
                )
                conn.commit()
                user_id = cur.lastrowid
        except sqlite3.IntegrityError:
            self._send_error_json("Este e-mail já está cadastrado.", HTTPStatus.CONFLICT)
            return
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = (int(user_id), time.time() + SESSION_TTL_SECONDS)
        self._send_json(
            {"token": token, "user": {"id": user_id, "name": name, "email": email, "role": "patient", "doctor": None}},
            HTTPStatus.CREATED,
        )

    def _login(self, body: dict) -> None:
        email = str(body.get("email", "")).strip().lower()
        password = str(body.get("password", ""))
        row = None
        user = None
        authenticated = False
        if len(email) <= MAX_EMAIL_LENGTH and len(password) <= MAX_PASSWORD_LENGTH:
            with db_connection() as conn:
                row = conn.execute(
                    "SELECT id, password_salt, password_hash FROM users WHERE email = ?",
                    (email,),
                ).fetchone()
                if row:
                    authenticated = verify_password(password, row["password_salt"], row["password_hash"])
                    if authenticated:
                        user = user_profile(conn, row["id"])
        if row is None:
            dummy_salt, dummy_hash = dummy_credentials()
            verify_password(password[:MAX_PASSWORD_LENGTH], dummy_salt, dummy_hash)
        if not authenticated or user is None:
            self._send_error_json("E-mail ou senha inválidos.", HTTPStatus.UNAUTHORIZED)
            return
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = (int(row["id"]), time.time() + SESSION_TTL_SECONDS)
        self._send_json({"token": token, "user": user})

    def _create_appointment(self, user_id: int, body: dict) -> None:
        doctor_id = self._parse_positive_int(body.get("doctor_id"))
        selected_date = str(body.get("date", "")).strip()
        selected_time = str(body.get("time", "")).strip()
        error = self._validate_appointment_fields(doctor_id, selected_date, selected_time)
        if error:
            self._send_error_json(error)
            return
        try:
            with db_connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if not conn.execute("SELECT 1 FROM doctors WHERE id = ? AND active = 1", (doctor_id,)).fetchone():
                    self._send_error_json("Profissional não encontrado.", HTTPStatus.NOT_FOUND)
                    return
                if selected_time not in allowed_times(conn, doctor_id, selected_date):
                    self._send_error_json("Horário fora da disponibilidade.", HTTPStatus.CONFLICT)
                    return
                if self._slot_is_booked(conn, doctor_id, selected_date, selected_time):
                    self._send_error_json("Horário indisponível. Escolha outro horário.", HTTPStatus.CONFLICT)
                    return
                cur = conn.execute(
                    """INSERT INTO appointments (user_id, doctor_id, appointment_date, appointment_time, status)
                       VALUES (?, ?, ?, ?, 'AGENDADA')""",
                    (user_id, doctor_id, selected_date, selected_time),
                )
                conn.commit()
                appointment_id = cur.lastrowid
        except sqlite3.IntegrityError:
            self._send_error_json("Horário indisponível. Escolha outro horário.", HTTPStatus.CONFLICT)
            return
        self._send_json({"message": "Consulta agendada com sucesso.", "appointment_id": appointment_id}, HTTPStatus.CREATED)

    def _reschedule_appointment(self, user_id: int, appointment_id: int, body: dict) -> None:
        doctor_id = self._parse_positive_int(body.get("doctor_id"))
        selected_date = str(body.get("date", "")).strip()
        selected_time = str(body.get("time", "")).strip()
        error = self._validate_appointment_fields(doctor_id, selected_date, selected_time)
        if error:
            self._send_error_json(error)
            return
        try:
            with db_connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if clinical.has_finalized_record(conn, appointment_id, user_id):
                    self._send_error_json("Consulta já realizada não pode ser reagendada.", HTTPStatus.CONFLICT)
                    return
                current = conn.execute(
                    "SELECT id FROM appointments WHERE id = ? AND user_id = ? AND status IN ('AGENDADA','CONFIRMADA')",
                    (appointment_id, user_id),
                ).fetchone()
                if not current:
                    self._send_error_json("Consulta ativa não encontrada.", HTTPStatus.NOT_FOUND)
                    return
                if not conn.execute("SELECT 1 FROM doctors WHERE id = ? AND active = 1", (doctor_id,)).fetchone():
                    self._send_error_json("Profissional não encontrado.", HTTPStatus.NOT_FOUND)
                    return
                if selected_time not in allowed_times(conn, doctor_id, selected_date):
                    self._send_error_json("Horário fora da disponibilidade.", HTTPStatus.CONFLICT)
                    return
                if self._slot_is_booked(conn, doctor_id, selected_date, selected_time, ignore_id=appointment_id):
                    self._send_error_json("Horário indisponível. Escolha outro horário.", HTTPStatus.CONFLICT)
                    return
                conn.execute(
                    """UPDATE appointments
                       SET doctor_id = ?, appointment_date = ?, appointment_time = ?, status = 'AGENDADA', updated_at = CURRENT_TIMESTAMP
                       WHERE id = ? AND user_id = ?""",
                    (doctor_id, selected_date, selected_time, appointment_id, user_id),
                )
                conn.commit()
        except sqlite3.IntegrityError:
            self._send_error_json("Horário indisponível. Escolha outro horário.", HTTPStatus.CONFLICT)
            return
        self._send_json({"message": "Consulta reagendada com sucesso."})

    @staticmethod
    def _slot_is_booked(
        conn: sqlite3.Connection,
        doctor_id: int,
        selected_date: str,
        selected_time: str,
        ignore_id: int | None = None,
    ) -> bool:
        sql = """SELECT 1 FROM appointments
                 WHERE doctor_id = ? AND appointment_date = ? AND appointment_time = ?
                   AND status IN ('AGENDADA','CONFIRMADA','REALIZADA')"""
        params: list[object] = [doctor_id, selected_date, selected_time]
        if ignore_id is not None:
            sql += " AND id <> ?"
            params.append(ignore_id)
        return conn.execute(sql, tuple(params)).fetchone() is not None

    @staticmethod
    def _parse_positive_int(value) -> int | None:
        try:
            number = int(value)
            return number if number > 0 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _valid_date(value: str) -> bool:
        try:
            parsed = date.fromisoformat(value)
            # Exige exatamente AAAA-MM-DD: o fromisoformat também aceita
            # "20260910" ou "2026-W37-4", que gravariam a mesma data com textos
            # diferentes e escapariam das checagens de horário/duplicidade.
            if parsed.isoformat() != value:
                return False
            return parsed >= current_datetime().date()
        except (TypeError, ValueError):
            return False

    def _validate_appointment_fields(self, doctor_id: int | None, selected_date: str, selected_time: str) -> str | None:
        if not doctor_id:
            return "Selecione um profissional."
        if not self._valid_date(selected_date):
            return "Selecione uma data válida a partir de hoje."
        if selected_time not in AVAILABLE_TIMES:
            return "Selecione um horário válido."
        if selected_time not in open_times_for(selected_date):
            return "Este horário já passou. Escolha outro horário."
        return None

    def _serve_static(self, requested_path: str) -> None:
        relative = "index.html" if requested_path in ("/", "") else requested_path.lstrip("/")
        candidate = (FRONTEND_DIR / relative).resolve()
        try:
            candidate.relative_to(FRONTEND_DIR.resolve())
        except ValueError:
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if not candidate.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content = candidate.read_bytes()
        content_type, _ = mimetypes.guess_type(candidate.name)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", (content_type or "application/octet-stream") + ("; charset=utf-8" if (content_type or "").startswith("text/") else ""))
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def main() -> None:
    initialize_database()
    server = ThreadingHTTPServer((HOST, PORT), AgendaSaudeHandler)
    print(f"AgendaSaúde disponível em http://{HOST}:{PORT}")
    print("Para encerrar, pressione Ctrl+C.")
    import sys
    if "--open-browser" in sys.argv:
        import webbrowser, threading
        threading.Timer(0.5, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
