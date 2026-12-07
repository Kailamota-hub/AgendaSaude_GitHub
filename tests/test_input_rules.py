"""Testes unitários das regras de entrada: e-mail, formato de data,
horários já passados no dia atual e credenciais fictícias do login."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import app  # noqa: E402

Handler = app.AgendaSaudeHandler
FIXED_NOW = datetime(2099, 1, 1, 10, 30)


class ValidEmailTest(unittest.TestCase):
    def test_aceita_emails_validos(self):
        for email in (
            "maria@agendasaude.demo",
            "nome.sobrenome+tag@exemplo.com.br",
            "a@b.co",
            "usuario_1@sub-dominio.exemplo.org",
            "Maria@Exemplo.COM",
        ):
            with self.subTest(email=email):
                self.assertTrue(app.valid_email(email))

    def test_rejeita_emails_invalidos(self):
        for email in (
            "",
            "@.",
            "a@.",
            "semarroba.com",
            "a@b",
            "a@.com",
            "a@b..com",
            "a@b.com.",
            "a@-b.com",
            "a@b-.com",
            "a b@c.com",
            "a@b c.com",
            "a@@b.com",
            "joão@exemplo.com",
        ):
            with self.subTest(email=email):
                self.assertFalse(app.valid_email(email))

    def test_rejeita_email_acima_do_limite(self):
        local = "a" * 64
        domain = ".".join(["b" * 60] * 4) + ".com"  # 248 caracteres
        email = f"{local}@{domain}"
        self.assertGreater(len(email), app.MAX_EMAIL_LENGTH)
        self.assertFalse(app.valid_email(email))


class ValidDateFormatTest(unittest.TestCase):
    def test_exige_formato_aaaa_mm_dd(self):
        # O fromisoformat aceita estes formatos, mas eles representariam a mesma
        # data com textos diferentes no banco.
        for value in ("20990910", "2099-W37-4", "2099-253"):
            with self.subTest(value=value):
                self.assertFalse(Handler._valid_date(value))
        self.assertTrue(Handler._valid_date("2099-09-10"))

    def test_rejeita_valores_nao_texto(self):
        self.assertFalse(Handler._valid_date(None))


@mock.patch.object(app, "current_datetime", return_value=FIXED_NOW)
class OpenTimesTest(unittest.TestCase):
    def test_hoje_remove_horarios_ja_passados(self, _now):
        self.assertEqual(
            app.open_times_for("2099-01-01"),
            ["11:00", "13:00", "14:00", "15:00", "16:00"],
        )

    def test_horario_exato_atual_ja_conta_como_passado(self, now):
        now.return_value = datetime(2099, 1, 1, 10, 0)
        self.assertNotIn("10:00", app.open_times_for("2099-01-01"))
        self.assertIn("11:00", app.open_times_for("2099-01-01"))

    def test_apos_ultimo_horario_nao_sobra_nada_hoje(self, now):
        now.return_value = datetime(2099, 1, 1, 16, 1)
        self.assertEqual(app.open_times_for("2099-01-01"), [])

    def test_datas_futuras_mantem_grade_completa(self, _now):
        self.assertEqual(app.open_times_for("2099-01-02"), app.AVAILABLE_TIMES)

    def test_retorna_copia_da_grade(self, _now):
        horarios = app.open_times_for("2099-01-02")
        horarios.clear()
        self.assertEqual(len(app.AVAILABLE_TIMES), 8)

    def test_validacao_rejeita_horario_que_ja_passou_hoje(self, _now):
        handler = object.__new__(Handler)
        self.assertEqual(
            handler._validate_appointment_fields(1, "2099-01-01", "09:00"),
            "Este horário já passou. Escolha outro horário.",
        )
        self.assertIsNone(handler._validate_appointment_fields(1, "2099-01-01", "11:00"))
        self.assertIsNone(handler._validate_appointment_fields(1, "2099-01-02", "08:00"))


class DummyCredentialsTest(unittest.TestCase):
    def test_credenciais_ficticias_sao_estaveis_e_nao_aceitam_senha_vazia(self):
        salt, hashed = app.dummy_credentials()
        self.assertEqual(app.dummy_credentials(), (salt, hashed))
        self.assertFalse(app.verify_password("", salt, hashed))
        self.assertFalse(app.verify_password("123456", salt, hashed))


if __name__ == "__main__":
    unittest.main()
