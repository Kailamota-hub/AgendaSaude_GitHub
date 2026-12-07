#!/usr/bin/env python3
"""Check de integração da área do profissional contra o servidor real.

Sobe ``backend/app.py`` com banco isolado (pasta temporária do sistema), percorre
o fluxo paciente -> profissional (e as restrições de admin/gestão) pela API com o
cabeçalho ``Origin`` do frontend e deixa o servidor em execução quando tudo passa
(para a verificação no navegador).

Uso:
    python scripts/check_integration.py          # sobe o servidor e verifica
    python scripts/check_integration.py --stop   # apenas encerra o servidor

Porta padrão 8765 (variável CHECK_PORT). Somente biblioteca padrão.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT_DIR = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("CHECK_PORT", "8765"))
HOST = "127.0.0.1"
BASE = f"http://{HOST}:{PORT}"
ORIGIN = BASE
WORK_DIR = Path(tempfile.gettempdir()) / "agendasaude-check"
DB_FILE = WORK_DIR / "agendasaude-check.db"
PID_FILE = WORK_DIR / "server.pid"
LOG_FILE = WORK_DIR / "server.log"
PATIENT_PASSWORD = "123456"
DEMO_PASSWORD = "Demo2026!"


class CheckFailure(Exception):
    pass


def port_in_use() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((HOST, PORT)) == 0


def stop_server() -> None:
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        except ValueError:
            pid = None
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
                print(f"Servidor anterior (PID {pid}) encerrado.")
            except OSError:
                pass  # processo já não existe
        PID_FILE.unlink(missing_ok=True)
    deadline = time.time() + 15
    while port_in_use() and time.time() < deadline:
        time.sleep(0.3)


def start_server() -> subprocess.Popen:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    stop_server()
    if port_in_use():
        raise CheckFailure(f"A porta {PORT} está ocupada por outro processo. Defina CHECK_PORT.")
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(DB_FILE) + suffix).unlink(missing_ok=True)

    env = dict(os.environ, AGENDA_PORT=str(PORT), AGENDA_HOST=HOST, AGENDA_DB_PATH=str(DB_FILE),
               PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    with open(LOG_FILE, "wb") as log:
        process = subprocess.Popen(
            [sys.executable, str(ROOT_DIR / "backend" / "app.py")],
            cwd=ROOT_DIR, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            close_fds=True, **kwargs,
        )
    PID_FILE.write_text(str(process.pid), encoding="utf-8")

    deadline = time.time() + 30
    while time.time() < deadline:
        if process.poll() is not None:
            raise CheckFailure(f"O servidor terminou ao iniciar. Log: {LOG_FILE}\n{tail_log()}")
        try:
            status, _, body = request("GET", "/api/health")
            if status == 200 and json.loads(body).get("status") == "ok":
                print(f"Servidor ativo em {BASE} (PID {process.pid}, banco {DB_FILE}).")
                return process
        except (URLError, OSError, ValueError):
            pass
        time.sleep(0.5)
    raise CheckFailure(f"/api/health não respondeu em 30s. Log: {LOG_FILE}\n{tail_log()}")


def tail_log(lines: int = 20) -> str:
    try:
        return "\n".join(LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def request(method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, str, str]:
    headers = {"Origin": ORIGIN, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read().decode("utf-8")
    except HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", ""), exc.read().decode("utf-8")


def api(method: str, path: str, expected: int, body: dict | None = None, token: str | None = None) -> dict:
    status, content_type, text = request(method, path, body, token)
    if status != expected:
        raise CheckFailure(f"{method} {path}: esperado HTTP {expected}, recebido {status}: {text[:300]}")
    if "application/json" not in content_type:
        raise CheckFailure(f"{method} {path}: resposta não é JSON (Content-Type: {content_type!r}).")
    payload = json.loads(text)
    if status >= 400 and not isinstance(payload.get("error"), str):
        raise CheckFailure(f"{method} {path}: erro sem envelope {{\"error\": ...}}: {text[:300]}")
    return payload


def check(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailure(message)
    print(f"  OK  {message}")


def login(email: str, password: str = DEMO_PASSWORD) -> dict:
    return api("POST", "/api/login", 200, {"email": email, "password": password})


def book_today(token: str, doctor_id: int) -> int:
    today = date.today().isoformat()
    slots = api("GET", f"/api/slots?doctor_id={doctor_id}&date={today}", 200)["slots"]
    if not slots:
        raise CheckFailure(f"Sem horários livres hoje para o profissional {doctor_id}.")
    created = api("POST", "/api/appointments", 201, {"doctor_id": doctor_id, "date": today, "time": slots[0]}, token)
    return int(created["appointment_id"])


def check_availability(admin_token: str) -> None:
    """Admin remove um horário da disponibilidade do profissional 1 e depois a restaura."""
    future = date.today() + timedelta(days=1)  # dia da semana diferente de hoje
    original = api("GET", "/api/manage/availability?doctor_id=1", 200, token=admin_token)["slots"]
    offered = api("GET", f"/api/slots?doctor_id=1&date={future.isoformat()}", 200)["slots"]
    check(bool(offered), f"/api/slots oferece horários em {future.isoformat()} antes da alteração")
    removed = offered[0]
    reduced = [s for s in original if not (s["weekday"] == future.weekday() and s["time"] == removed)]
    api("POST", "/api/manage/availability", 200, {"doctor_id": 1, "slots": reduced}, admin_token)
    after = api("GET", f"/api/slots?doctor_id=1&date={future.isoformat()}", 200)["slots"]
    check(removed not in after and len(after) == len(offered) - 1,
          f"Admin removeu {removed} (dia da semana {future.weekday()}) e /api/slots deixou de oferecê-lo")
    api("POST", "/api/manage/availability", 200, {"doctor_id": 1, "slots": original}, admin_token)
    restored = api("GET", f"/api/slots?doctor_id=1&date={future.isoformat()}", 200)["slots"]
    check(restored == offered, "Disponibilidade completa restaurada")


def run_checks() -> None:
    status, content_type, text = request("GET", "/")
    check(status == 200 and "text/html" in content_type and "<html" in text.lower(), "GET / devolve o HTML do frontend")

    status, content_type, _ = request("GET", "/api/")
    check(status == 404 and "application/json" in content_type, "GET /api/ devolve JSON (404), não HTML")

    pro_login = login("profissional@agendasaude.demo")
    doctor_token = pro_login["token"]
    user = pro_login["user"]
    check(user["role"] == "professional" and user["doctor"] and user["doctor"]["id"] == 1,
          "Login do profissional: role professional e doctor.id 1")
    me = api("GET", "/api/me", 200, token=doctor_token)["user"]
    check(me["role"] == "professional" and me["doctor"]["id"] == 1 and "created_at" in me,
          "GET /api/me do profissional")

    patient_login = login("maria@agendasaude.demo", PATIENT_PASSWORD)
    patient_token = patient_login["token"]
    check(patient_login["user"]["role"] == "patient" and patient_login["user"]["doctor"] is None,
          "Login da paciente: role patient e doctor null")

    admin_login = login("admin@agendasaude.demo")
    admin_token = admin_login["token"]
    check(admin_login["user"]["role"] == "admin" and admin_login["user"]["doctor"] is None,
          "Login do admin: role admin e doctor null")
    api("GET", "/api/doctor/agenda", 403, token=admin_token)
    check(True, "Admin em /api/doctor/agenda -> 403 (prontuário fora da gestão)")
    overview = api("GET", "/api/manage/overview", 200, token=admin_token)
    check(overview.get("role") == "admin" and isinstance(overview.get("appointments"), list),
          "Admin em /api/manage/overview -> 200")

    api("GET", "/api/doctor/agenda", 403, token=patient_token)
    check(True, "Token de paciente em /api/doctor/agenda -> 403")
    api("GET", "/api/doctor/agenda", 401)
    check(True, "Sem token em /api/doctor/agenda -> 401")

    check_availability(admin_token)

    appointment_id = book_today(patient_token, 1)
    check(appointment_id > 0, f"Paciente agendou consulta de hoje com o profissional 1 (id {appointment_id})")

    agenda = api("GET", "/api/doctor/agenda", 200, token=doctor_token)
    items = [item for day in agenda["days"] for item in day["appointments"]]
    mine = [item for item in items if item["id"] == appointment_id]
    check(len(agenda["days"]) == 7, "Agenda semanal com 7 dias")
    check(bool(mine) and mine[0]["record_status"] == "PENDENTE" and mine[0]["status"] == "AGENDADA"
          and mine[0]["patient"]["email"] == "maria@agendasaude.demo",
          "Consulta aparece na agenda (AGENDADA, record_status PENDENTE)")
    check(set(agenda["summary"]) >= {"total", "finalized", "pending"}, "Agenda traz summary total/finalized/pending")
    api("GET", "/api/doctor/agenda?start=2026-13-40", 400, token=doctor_token)
    check(True, "start inválido -> 400")

    record_path = f"/api/doctor/appointments/{appointment_id}/record"
    bundle = api("GET", record_path, 200, token=doctor_token)
    check(bundle["record"] is None and bundle["editable"] is True and isinstance(bundle["history"], list),
          "GET do prontuário: record null, editable true")

    draft = {"chief_complaint": "Dor de cabeça há 3 dias", "blood_pressure": "130/85",
             "heart_rate": 78, "temperature": 36.8, "finalize": False}
    bundle = api("PUT", record_path, 200, draft, doctor_token)
    check(bundle["record"]["status"] == "RASCUNHO" and bundle["record"]["heart_rate"] == 78
          and bundle["appointment"]["status"] == "AGENDADA",
          "PUT rascunho -> RASCUNHO (consulta segue AGENDADA)")

    api("PUT", record_path, 400, {**draft, "finalize": True}, doctor_token)
    check(True, "Finalizar sem diagnóstico -> 400")
    api("PUT", record_path, 400, {**draft, "heart_rate": 999}, doctor_token)
    check(True, "heart_rate fora da faixa -> 400")

    final = {**draft, "diagnosis": "Cefaleia tensional", "prescription": "Analgésico se dor", "finalize": True}
    bundle = api("PUT", record_path, 200, final, doctor_token)
    check(bundle["record"]["status"] == "FINALIZADO" and bundle["record"]["finalized_at"] and bundle["editable"] is False
          and bundle["appointment"]["status"] == "REALIZADA",
          "PUT finalizar -> FINALIZADO com finalized_at e consulta REALIZADA")
    patient_items = api("GET", "/api/appointments", 200, token=patient_token)["appointments"]
    check(any(a["id"] == appointment_id and a["status"] == "REALIZADA" for a in patient_items),
          "Paciente vê a consulta como REALIZADA em /api/appointments")
    api("PUT", record_path, 409, final, doctor_token)
    check(True, "Alterar prontuário finalizado -> 409")

    agenda = api("GET", "/api/doctor/agenda", 200, token=doctor_token)
    done = [i for d in agenda["days"] for i in d["appointments"] if i["id"] == appointment_id]
    check(agenda["summary"]["finalized"] >= 1 and done and done[0]["status"] == "REALIZADA",
          "Resumo da agenda conta consulta finalizada (status REALIZADA)")

    api("DELETE", f"/api/appointments/{appointment_id}", 409, token=patient_token)
    check(True, "Paciente não cancela consulta já realizada -> 409")
    reschedule = {"doctor_id": 1, "date": date.today().isoformat(), "time": "16:00"}
    api("PUT", f"/api/appointments/{appointment_id}", 409, reschedule, patient_token)
    check(True, "Paciente não reagenda consulta já realizada -> 409")

    other = login("beatriz.oliveira@agendasaude.demo")
    check(other["user"]["role"] == "professional" and other["user"]["doctor"]["id"] == 2,
          "Login de outra profissional (Beatriz, doctor.id 2)")
    api("GET", record_path, 404, token=other["token"])
    check(True, "Outra profissional (Beatriz) não acessa o prontuário -> 404")

    second_id = book_today(patient_token, 1)
    bundle = api("GET", f"/api/doctor/appointments/{second_id}/record", 200, token=doctor_token)
    history_ids = [item["appointment_id"] for item in bundle["history"]]
    check(appointment_id in history_ids and second_id not in history_ids
          and bundle["history"][0]["diagnosis"] == "Cefaleia tensional",
          "Nova consulta mostra a anterior finalizada no histórico")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if "--stop" in sys.argv[1:]:
        stop_server()
        print("Servidor de verificação encerrado.")
        return 0
    try:
        start_server()
        run_checks()
    except (CheckFailure, URLError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"FALHA: {exc}")
        print(f"Log do servidor: {LOG_FILE}")
        stop_server()
        return 1
    print(f"Integração OK - servidor segue ativo em {BASE} (encerre com: python scripts/check_integration.py --stop)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
