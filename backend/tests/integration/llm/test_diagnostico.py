"""Diagnóstico del LLM por pasos contra el LiteLLM simulado."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from cuadro_mando.config import LlmSettings
from cuadro_mando.diagnostics import Step, StepStatus
from cuadro_mando.diagnostics.llm import LlmDiagnosis, diagnose_llm, list_models
from tests.support.fake_llm import FakeLlm, completion, fake_llm
from tests.support.tls import create_server_cert


@pytest.fixture
def llm() -> Any:
    with fake_llm() as server:
        yield server


@pytest.fixture(autouse=True)
def _sin_proxy_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)


def _settings(base_url: str, **values: Any) -> LlmSettings:
    return LlmSettings(
        **{
            "enabled": True,
            "base_url": base_url,
            "api_key": "sk-prueba",
            "model": "general",
            **values,
        }
    )


def _steps(result: LlmDiagnosis) -> dict[str, Step]:
    return {s.key: s for s in result.diagnosis.steps}


def _status(result: LlmDiagnosis) -> dict[str, StepStatus]:
    return {k: s.status for k, s in _steps(result).items()}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_todo_correcto_con_modelo_por_caso_de_uso(llm: FakeLlm) -> None:
    llm.reply(completion("OK", model="general-2026"))
    result = diagnose_llm(_settings(llm.url, model_sql="sql-coder"), user="ana")

    assert result.diagnosis.ok
    assert list(_status(result)) == [
        "config",
        "route",
        "dns",
        "tcp",
        "tls",
        "api",
        "models",
        "key",
        "limits",
        "chat",
        "chat_sql",
    ]
    assert _status(result)["tls"] == StepStatus.SKIPPED  # http://
    # Sin /key/info ni /model/info (no es LiteLLM) se omiten.
    assert _status(result)["key"] == StepStatus.SKIPPED
    assert _status(result)["limits"] == StepStatus.SKIPPED
    assert "general, sql-coder" in _steps(result)["api"].message
    assert result.reply is not None
    assert result.reply.model == "general-2026"
    assert llm.requests[0].path == "/v1/models"
    assert llm.requests[0].headers["Authorization"] == "Bearer sk-prueba"
    assert [r.path for r in llm.requests[1:3]] == ["/key/info", "/model/info"]
    assert llm.requests[3].body["user"] == "ana"
    assert llm.last.body["model"] == "sql-coder"


def test_clave_no_valida(llm: FakeLlm) -> None:
    llm.reply_get({"error": {"message": "Authentication Error, Invalid key"}}, status=401)
    result = diagnose_llm(_settings(llm.url))

    api = _steps(result)["api"]
    assert api.status == StepStatus.FAILED
    assert api.code == "LLM-401"
    assert "Invalid key" in api.message
    assert api.hint is not None
    assert "CM_LLM__API_KEY" in api.hint
    assert _status(result)["chat"] == StepStatus.SKIPPED


def test_url_sin_api(llm: FakeLlm) -> None:
    llm.reply_get({"detail": "Not Found"}, status=404)
    result = diagnose_llm(_settings(llm.url))

    assert _steps(result)["api"].code == "LLM-404"


def test_respuesta_que_no_es_la_api(llm: FakeLlm) -> None:
    llm.reply_get("<html><body>Iniciar sesión</body></html>")
    result = diagnose_llm(_settings(llm.url))

    api = _steps(result)["api"]
    assert api.code == "PROTOCOLO"
    assert api.hint is not None
    assert "interfaz web" in api.hint


def test_modelo_que_no_existe(llm: FakeLlm) -> None:
    result = diagnose_llm(_settings(llm.url, model="gpt-4o"))

    models = _steps(result)["models"]
    assert models.status == StepStatus.FAILED
    assert models.code == "LLM-modelo"
    assert models.hint is not None
    assert "general" in models.hint
    assert not any(r.path.endswith("/chat/completions") for r in llm.requests)


def test_url_con_v1(llm: FakeLlm) -> None:
    result = diagnose_llm(_settings(f"{llm.url}/v1"))

    config = _steps(result)["config"]
    assert config.status == StepStatus.FAILED
    assert config.hint is not None
    assert config.hint.endswith(llm.url)
    assert llm.requests == []


def test_respuesta_lenta(llm: FakeLlm) -> None:
    llm.reply(completion("tarde"), delay=1.5)
    result = diagnose_llm(_settings(llm.url, timeout_seconds=1))

    chat = _steps(result)["chat"]
    assert chat.status == StepStatus.FAILED
    assert chat.code == "LLM-tiempo"


def test_limite_de_gasto(llm: FakeLlm) -> None:
    llm.reply({"error": {"message": "Budget has been exceeded"}}, status=429)
    result = diagnose_llm(_settings(llm.url))

    chat = _steps(result)["chat"]
    assert chat.code == "LLM-429"
    assert "Budget" in chat.message


def test_sin_servicio_en_el_puerto() -> None:
    result = diagnose_llm(_settings(f"http://127.0.0.1:{_free_port()}"))

    assert _steps(result)["tcp"].code == "TCP-rechazada"
    assert _status(result)["api"] == StepStatus.SKIPPED


def test_tls_con_y_sin_la_ca(tmp_path: Path) -> None:
    certs = create_server_cert(tmp_path, ["localhost"])
    with fake_llm(tls=certs) as llm:
        sin_ca = diagnose_llm(_settings(llm.url))
        con_ca = diagnose_llm(_settings(llm.url, ca_file=certs.ca_file))

    tls = _steps(sin_ca)["tls"]
    assert tls.status == StepStatus.FAILED
    assert tls.code is not None
    assert tls.code.startswith("TLS")
    assert con_ca.diagnosis.ok
    assert _status(con_ca)["tls"] != StepStatus.FAILED


def test_proxy_del_entorno_que_no_llega(monkeypatch: pytest.MonkeyPatch) -> None:
    with fake_llm() as proxy:
        monkeypatch.setenv("HTTP_PROXY", proxy.url)
        proxy.reply_get("Bad Gateway", status=502)
        result = diagnose_llm(_settings("http://litellm.interno:4000"))

    steps = _steps(result)
    assert "HTTP_PROXY" in steps["route"].message
    assert steps["dns"].status != StepStatus.FAILED  # se resuelve el proxy, no el LLM
    api = steps["api"]
    assert api.code == "LLM-502"
    assert api.hint is not None
    assert "NO_PROXY" in api.hint
    assert proxy.last.path == "http://litellm.interno:4000/v1/models"


def test_desactivado_se_prueba_igualmente(llm: FakeLlm) -> None:
    result = diagnose_llm(_settings(llm.url, enabled=False))

    config = _steps(result)["config"]
    assert config.status == StepStatus.WARNING
    assert result.diagnosis.ok


def _litellm(llm: FakeLlm, **key: Any) -> None:
    llm.model_info = [
        {"model_name": "general", "model_info": {"max_input_tokens": 8000, "max_tokens": 1000}},
        {"model_name": "sql-coder", "model_info": {"max_input_tokens": 128000}},
    ]
    llm.key_info = {"models": ["general", "sql-coder"], "spend": 1.5, "max_budget": 10} | key


def test_con_litellm_revisa_la_clave_y_los_limites(llm: FakeLlm) -> None:
    _litellm(llm, expires="2099-01-01T00:00:00Z")
    result = diagnose_llm(_settings(llm.url, model_sql="sql-coder"))

    assert result.diagnosis.ok
    key = _steps(result)["key"]
    assert key.status == StepStatus.OK
    assert "gasto 1.50 de 10.00" in key.message
    assert "caduca el 2099-01-01" in key.message
    limits = _steps(result)["limits"]
    # max_tokens 2000 > salida 1000 de «general»; el contexto (30 000 / 4) + 2000 > 8000.
    assert limits.status == StepStatus.WARNING
    assert limits.hint is not None
    assert "general: max_tokens (2000) supera su salida (1000)" in limits.hint
    assert "supera su entrada (8000)" in limits.hint
    assert "sql-coder" not in limits.hint


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ({"blocked": True}, "bloqueada"),
        ({"expires": "2000-01-01T00:00:00"}, "caducó el 2000-01-01"),
        ({"spend": 10}, "Presupuesto agotado"),
    ],
)
def test_clave_que_no_sirve(llm: FakeLlm, key: dict[str, Any], message: str) -> None:
    _litellm(llm, **key)
    result = diagnose_llm(_settings(llm.url))

    failure = result.diagnosis.failure
    assert failure is not None
    assert failure.key == "key"
    assert message in failure.message
    # No se llega a pedir respuesta al modelo.
    assert not any(r.path == "/v1/chat/completions" for r in llm.requests)


def test_modelos_del_servidor_con_sus_limites(llm: FakeLlm) -> None:
    _litellm(llm)
    found = list_models(_settings(llm.url))

    assert found.error is None
    assert [(m.name, m.max_input_tokens, m.max_output_tokens) for m in found.models] == [
        ("general", 8000, 1000),
        ("modelo-de-pruebas", None, None),
        ("sql-coder", 128000, None),
    ]


def test_modelos_del_servidor_con_clave_no_valida(llm: FakeLlm) -> None:
    llm.reply_get({"error": {"message": "Invalid key"}}, status=401)
    found = list_models(_settings(llm.url))

    assert found.models == []
    assert found.error is not None
    assert found.hint is not None
