"""AgendaSaúde - regras da área do profissional (agenda semanal e prontuário).

Funções puras que recebem uma conexão SQLite e valores já extraídos da
requisição. O mapeamento para HTTP fica em ``app.py``:
``ValidationError`` → 400, ``NotFound`` → 404 e ``Conflict`` → 409.
Contrato (v1.2): docs/misiones/2026-12-07-eb5c10f024164214879026872c370dfe/
entregables/profissional-api-contract/openapi-area-profissional.yaml
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

MAX_TEXT_LENGTH = 4000
TEXT_FIELDS = {
    "chief_complaint": "queixa principal",
    "anamnesis": "anamnese",
    "physical_exam": "exame físico",
    "diagnosis": "diagnóstico",
    "prescription": "prescrição",
    "notes": "observações",
}
# campo: (rótulo, mínimo, máximo, somente inteiros)
NUMERIC_FIELDS = {
    "heart_rate": ("frequência cardíaca", 20, 250, True),
    "temperature": ("temperatura", 30, 45, False),
    "weight": ("peso", 0.5, 400, False),
    "height": ("altura", 30, 250, True),
}
CLINICAL_FIELDS = (*TEXT_FIELDS, "blood_pressure", *NUMERIC_FIELDS)
BLOOD_PRESSURE_RE = re.compile(r"^\d{2,3}/\d{2,3}$")
HISTORY_LIMIT = 10
# Status de consulta que aparecem na agenda do profissional (canceladas ficam de fora).
AGENDA_STATUSES = ("AGENDADA", "CONFIRMADA", "REALIZADA")


class ClinicalError(Exception):
    """Erro de regra de negócio com mensagem pronta para o usuário (pt-BR)."""


class ValidationError(ClinicalError):
    pass


class NotFound(ClinicalError):
    pass


class Conflict(ClinicalError):
    pass


def week_bounds(reference: date) -> tuple[date, date]:
    """Segunda-feira e domingo da semana que contém ``reference``."""
    monday = reference - timedelta(days=reference.weekday())
    return monday, monday + timedelta(days=6)


def parse_week_start(value: str | None) -> date:
    """Converte o parâmetro ``start`` (opcional) em data; inválido → ValidationError."""
    if value is None:
        return date.today()
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValidationError("Informe start no formato AAAA-MM-DD.") from exc


def _doctor_ref(conn: sqlite3.Connection, doctor_id: int) -> dict:
    row = conn.execute("SELECT id, name, specialty FROM doctors WHERE id = ?", (doctor_id,)).fetchone()
    if row is None:
        raise NotFound("Profissional não encontrado.")
    return {"id": row["id"], "name": row["name"], "specialty": row["specialty"]}


def build_week_agenda(conn: sqlite3.Connection, doctor_id: int, reference: date) -> dict:
    """Agenda semanal (sempre 7 dias) com as consultas não canceladas do profissional."""
    week_start, week_end = week_bounds(reference)
    doctor = _doctor_ref(conn, doctor_id)
    rows = conn.execute(
        """SELECT a.id, a.appointment_date, a.appointment_time, a.status,
                  u.id AS patient_id, u.name AS patient_name, u.email AS patient_email,
                  cr.status AS record_status
           FROM appointments a
           JOIN users u ON u.id = a.user_id
           LEFT JOIN clinical_records cr ON cr.appointment_id = a.id
           WHERE a.doctor_id = ? AND a.status IN (?, ?, ?)
             AND a.appointment_date BETWEEN ? AND ?
           ORDER BY a.appointment_date, a.appointment_time, a.id""",
        (doctor_id, *AGENDA_STATUSES, week_start.isoformat(), week_end.isoformat()),
    ).fetchall()

    days = [
        {"date": (week_start + timedelta(days=offset)).isoformat(), "appointments": []}
        for offset in range(7)
    ]
    by_date = {day["date"]: day["appointments"] for day in days}
    finalized = 0
    for row in rows:
        record_status = row["record_status"] or "PENDENTE"
        if record_status == "FINALIZADO":
            finalized += 1
        by_date[row["appointment_date"]].append({
            "id": row["id"],
            "appointment_date": row["appointment_date"],
            "appointment_time": row["appointment_time"],
            "status": row["status"],
            "patient": {"id": row["patient_id"], "name": row["patient_name"], "email": row["patient_email"]},
            "record_status": record_status,
        })
    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "doctor": doctor,
        "summary": {"total": len(rows), "finalized": finalized, "pending": len(rows) - finalized},
        "days": days,
    }


def _load_appointment(conn: sqlite3.Connection, doctor_id: int, appointment_id: int) -> dict:
    row = conn.execute(
        """SELECT a.id, a.appointment_date, a.appointment_time, a.status,
                  d.id AS doctor_id, d.name AS doctor_name, d.specialty,
                  u.id AS patient_id, u.name AS patient_name, u.email AS patient_email
           FROM appointments a
           JOIN doctors d ON d.id = a.doctor_id
           JOIN users u ON u.id = a.user_id
           WHERE a.id = ? AND a.doctor_id = ?""",
        (appointment_id, doctor_id),
    ).fetchone()
    if row is None:
        raise NotFound("Consulta não encontrada.")
    return {
        "id": row["id"],
        "appointment_date": row["appointment_date"],
        "appointment_time": row["appointment_time"],
        "status": row["status"],
        "doctor": {"id": row["doctor_id"], "name": row["doctor_name"], "specialty": row["specialty"]},
        "patient": {"id": row["patient_id"], "name": row["patient_name"], "email": row["patient_email"]},
    }


def _load_record(conn: sqlite3.Connection, appointment_id: int) -> dict | None:
    row = conn.execute(
        f"""SELECT id, appointment_id, status, {", ".join(CLINICAL_FIELDS)},
                   created_at, updated_at, finalized_at
            FROM clinical_records WHERE appointment_id = ?""",
        (appointment_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _load_history(conn: sqlite3.Connection, patient_id: int, appointment_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT cr.appointment_id, a.appointment_date, a.appointment_time,
                  d.id AS doctor_id, d.name AS doctor_name, d.specialty,
                  cr.chief_complaint, cr.diagnosis, cr.prescription, cr.finalized_at
           FROM clinical_records cr
           JOIN appointments a ON a.id = cr.appointment_id
           JOIN doctors d ON d.id = a.doctor_id
           WHERE cr.patient_id = ? AND cr.status = 'FINALIZADO' AND cr.appointment_id <> ?
           ORDER BY a.appointment_date DESC, a.appointment_time DESC, cr.finalized_at DESC, cr.id DESC
           LIMIT ?""",
        (patient_id, appointment_id, HISTORY_LIMIT),
    ).fetchall()
    return [
        {
            "appointment_id": row["appointment_id"],
            "appointment_date": row["appointment_date"],
            "appointment_time": row["appointment_time"],
            "doctor": {"id": row["doctor_id"], "name": row["doctor_name"], "specialty": row["specialty"]},
            "chief_complaint": row["chief_complaint"],
            "diagnosis": row["diagnosis"],
            "prescription": row["prescription"],
            "finalized_at": row["finalized_at"],
        }
        for row in rows
    ]


def _is_editable(appointment: dict, record: dict | None, today: date) -> bool:
    return (
        appointment["status"] != "CANCELADA"
        and appointment["appointment_date"] <= today.isoformat()
        and (record is None or record["status"] != "FINALIZADO")
    )


def load_record_bundle(
    conn: sqlite3.Connection, doctor_id: int, appointment_id: int, today: date | None = None
) -> dict:
    """Consulta, prontuário atual, indicador de edição e histórico do paciente."""
    today = today or date.today()
    appointment = _load_appointment(conn, doctor_id, appointment_id)
    record = _load_record(conn, appointment_id)
    return {
        "appointment": appointment,
        "record": record,
        "editable": _is_editable(appointment, record, today),
        "history": _load_history(conn, appointment["patient"]["id"], appointment_id),
    }


def _normalize_text(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"O campo {label} deve ser um texto.")
    value = value.strip()
    if not value:
        return None
    if len(value) > MAX_TEXT_LENGTH:
        raise ValidationError(f"O campo {label} deve ter no máximo {MAX_TEXT_LENGTH} caracteres.")
    return value


def _normalize_number(value: object, label: str, minimum: float, maximum: float, integer: bool) -> int | float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        kind = "um número inteiro" if integer else "um número"
        raise ValidationError(f"O campo {label} deve ser {kind}.")
    if integer and not isinstance(value, int):
        raise ValidationError(f"O campo {label} deve ser um número inteiro.")
    if not minimum <= value <= maximum:
        raise ValidationError(f"O campo {label} deve estar entre {minimum:g} e {maximum:g}.")
    return value if integer else float(value)


def validate_record_payload(body: dict) -> tuple[dict, bool]:
    """Valida e normaliza o corpo do PUT; retorna (campos clínicos, finalize)."""
    fields: dict[str, object] = {}
    for field, label in TEXT_FIELDS.items():
        fields[field] = _normalize_text(body.get(field), label)

    blood_pressure = _normalize_text(body.get("blood_pressure"), "pressão arterial")
    if blood_pressure is not None and not BLOOD_PRESSURE_RE.match(blood_pressure):
        raise ValidationError("O campo pressão arterial deve estar no formato SIS/DIA (ex.: 120/80).")
    fields["blood_pressure"] = blood_pressure

    for field, (label, minimum, maximum, integer) in NUMERIC_FIELDS.items():
        fields[field] = _normalize_number(body.get(field), label, minimum, maximum, integer)

    finalize = body.get("finalize", False)
    if finalize is None:
        finalize = False
    if not isinstance(finalize, bool):
        raise ValidationError("O campo finalize deve ser verdadeiro ou falso.")
    return fields, finalize


def save_record(
    conn: sqlite3.Connection,
    doctor_id: int,
    appointment_id: int,
    body: dict,
    today: date | None = None,
) -> dict:
    """Salva rascunho ou finaliza o prontuário e devolve o RecordBundle atualizado.

    Finalizar também marca a consulta como REALIZADA (se AGENDADA/CONFIRMADA) na mesma transação.
    """
    today = today or date.today()
    appointment = _load_appointment(conn, doctor_id, appointment_id)
    if appointment["status"] == "CANCELADA":
        raise Conflict("Consulta cancelada não pode receber prontuário.")
    if appointment["appointment_date"] > today.isoformat():
        raise Conflict("A consulta ainda não ocorreu; o prontuário só pode ser preenchido a partir da data da consulta.")
    current = _load_record(conn, appointment_id)
    if current is not None and current["status"] == "FINALIZADO":
        raise Conflict("Prontuário já finalizado não pode ser alterado.")

    fields, finalize = validate_record_payload(body)
    if finalize and (not fields["chief_complaint"] or not fields["diagnosis"]):
        raise ValidationError("Para finalizar, preencha a queixa principal e o diagnóstico.")

    status = "FINALIZADO" if finalize else "RASCUNHO"
    values = [fields[name] for name in CLINICAL_FIELDS]
    try:
        if current is None:
            conn.execute(
                f"""INSERT INTO clinical_records
                    (appointment_id, doctor_id, patient_id, status, {", ".join(CLINICAL_FIELDS)}, finalized_at)
                    VALUES (?, ?, ?, ?, {", ".join("?" for _ in CLINICAL_FIELDS)},
                            CASE WHEN ? THEN CURRENT_TIMESTAMP END)""",
                (appointment_id, doctor_id, appointment["patient"]["id"], status, *values, finalize),
            )
        else:
            cur = conn.execute(
                f"""UPDATE clinical_records
                    SET {", ".join(f"{name} = ?" for name in CLINICAL_FIELDS)},
                        status = ?, doctor_id = ?, updated_at = CURRENT_TIMESTAMP,
                        finalized_at = CASE WHEN ? THEN CURRENT_TIMESTAMP END
                    WHERE appointment_id = ? AND status = 'RASCUNHO'""",
                (*values, status, doctor_id, finalize, appointment_id),
            )
            if cur.rowcount == 0:
                raise Conflict("Prontuário já finalizado não pode ser alterado.")
        if finalize:
            conn.execute(
                """UPDATE appointments SET status = 'REALIZADA', updated_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status IN ('AGENDADA', 'CONFIRMADA')""",
                (appointment_id,),
            )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise Conflict("O prontuário foi alterado por outra requisição. Recarregue e tente novamente.") from exc
    except Conflict:
        conn.rollback()
        raise
    return load_record_bundle(conn, doctor_id, appointment_id, today)


def has_finalized_record(conn: sqlite3.Connection, appointment_id: int, user_id: int) -> bool:
    """Verdadeiro se a consulta do paciente já tem prontuário FINALIZADO."""
    return conn.execute(
        """SELECT 1 FROM clinical_records cr
           JOIN appointments a ON a.id = cr.appointment_id
           WHERE cr.appointment_id = ? AND a.user_id = ? AND cr.status = 'FINALIZADO'""",
        (appointment_id, user_id),
    ).fetchone() is not None
