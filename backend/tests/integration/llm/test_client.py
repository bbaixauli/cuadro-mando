"""Cliente LiteLLM contra un servidor simulado: petición, modelos, errores, proxy y CA propia."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cuadro_mando.config import LlmSettings
from cuadro_mando.llm.client import (
    LlmClient,
    LlmDisabledError,
    LlmError,
    LlmTimeoutError,
    LlmUseCase,
    Message,
)
from tests.support.fake_llm import completion, fake_llm
from tests.support.tls import create_server_cert

PREGUNTA = [Message("system", "Eres un asistente."), Message("user", "Hola")]


def _client(**values: Any) -> LlmClient:
    return LlmClient(LlmSettings(**{"enabled": True, "model": "general", **values}))


def test_peticion_y_respuesta() -> None:
    with fake_llm() as llm:
        llm.reply(completion("SELECT 1", model="general-v2", prompt_tokens=40))
        client = _client(base_url=llm.url, api_key="sk-secreta", max_tokens=500)
        reply = client.chat(PREGUNTA, use_case=LlmUseCase.SQL, user="ana", json_mode=True)

    assert reply.content == "SELECT 1"
    assert reply.model == "general-v2"
    assert (reply.prompt_tokens, reply.completion_tokens, reply.total_tokens) == (40, 3, 43)
    assert not reply.truncated
    assert reply.usage()["total_tokens"] == 43

    peticion = llm.last
    assert peticion.path == "/v1/chat/completions"
    assert peticion.headers["Authorization"] == "Bearer sk-secreta"
    assert peticion.headers["X-Cuadro-Mando-Use-Case"] == "sql"
    assert peticion.body == {
        "model": "general",
        "messages": [
            {"role": "system", "content": "Eres un asistente."},
            {"role": "user", "content": "Hola"},
        ],
        "max_tokens": 500,
        "temperature": 0.2,
        "user": "ana",
        "response_format": {"type": "json_object"},
    }


def test_modelo_por_caso_de_uso() -> None:
    with fake_llm() as llm:
        client = _client(base_url=llm.url + "/", model_sql="sql-coder")
        client.chat(PREGUNTA, use_case=LlmUseCase.SQL)
        client.chat(PREGUNTA, use_case=LlmUseCase.ANALYSIS)
    assert [r.body["model"] for r in llm.requests] == ["sql-coder", "general"]
    assert all(r.path == "/v1/chat/completions" for r in llm.requests)

    sin_defecto = _client(base_url=llm.url, model=None, model_sql="sql-coder")
    assert sin_defecto.available(LlmUseCase.SQL)
    assert not sin_defecto.available(LlmUseCase.DASHBOARD)
    with pytest.raises(LlmDisabledError, match="dashboard"):
        sin_defecto.chat(PREGUNTA, use_case=LlmUseCase.DASHBOARD)


def test_desactivado_no_llama() -> None:
    with fake_llm() as llm:
        client = LlmClient(LlmSettings(enabled=False, base_url=llm.url, model="general"))
        assert not client.enabled
        with pytest.raises(LlmDisabledError):
            client.chat(PREGUNTA, use_case=LlmUseCase.SQL)
    assert llm.requests == []


def test_errores() -> None:
    with fake_llm() as llm:
        client = _client(base_url=llm.url, timeout_seconds=0.5)

        llm.reply({"error": {"message": "Budget exceeded"}}, status=429)
        with pytest.raises(LlmError) as rechazo:
            client.chat(PREGUNTA, use_case=LlmUseCase.SQL)
        assert rechazo.value.detail == {"status": 429, "error": "Budget exceeded"}
        assert rechazo.value.status_code == 502

        llm.reply({"choices": []})
        with pytest.raises(LlmError, match="formato"):
            client.chat(PREGUNTA, use_case=LlmUseCase.SQL)

        llm.reply("esto no es JSON")
        with pytest.raises(LlmError, match="formato"):
            client.chat(PREGUNTA, use_case=LlmUseCase.SQL)

        llm.reply(completion("tarde"), delay=1.5)
        with pytest.raises(LlmTimeoutError):
            client.chat(PREGUNTA, use_case=LlmUseCase.SQL)

        llm.reply(completion("a medias", finish_reason="length"))
        assert client.chat(PREGUNTA, use_case=LlmUseCase.SQL).truncated

    # Servidor apagado.
    with pytest.raises(LlmError, match="contactar"):
        client.chat(PREGUNTA, use_case=LlmUseCase.SQL)


def test_proxy_propio() -> None:
    """Con ``proxy``, la petición va al proxy con la URL absoluta del LLM."""
    with fake_llm() as proxy:
        client = _client(base_url="http://litellm.interno:4000", proxy=proxy.url)
        assert client.chat(PREGUNTA, use_case=LlmUseCase.SQL).content == "OK"
    assert proxy.last.path == "http://litellm.interno:4000/v1/chat/completions"


def test_proxy_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin ``proxy`` se usan ``HTTP(S)_PROXY`` y ``NO_PROXY``."""
    with fake_llm() as proxy:
        monkeypatch.setenv("HTTP_PROXY", proxy.url)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        _client(base_url="http://litellm.interno:4000").chat(PREGUNTA, use_case=LlmUseCase.SQL)
        assert proxy.last.path == "http://litellm.interno:4000/v1/chat/completions"

        # Con un proxy propio no se mira el entorno.
        with fake_llm() as otro:
            _client(base_url="http://litellm.interno:4000", proxy=otro.url).chat(
                PREGUNTA, use_case=LlmUseCase.SQL
            )
        assert len(proxy.requests) == 1
        assert len(otro.requests) == 1


def test_ca_propia(tmp_path: Path) -> None:
    certs = create_server_cert(tmp_path, ["localhost"])
    with fake_llm(tls=certs) as llm:
        # Sin la CA, el certificado no es de confianza.
        with pytest.raises(LlmError, match="contactar"):
            _client(base_url=llm.url).chat(PREGUNTA, use_case=LlmUseCase.SQL)
        reply = _client(base_url=llm.url, ca_file=certs.ca_file).chat(
            PREGUNTA, use_case=LlmUseCase.SQL
        )
        assert reply.content == "OK"
        # Sin verificar (solo para pruebas) también conecta.
        assert (
            _client(base_url=llm.url, tls_verify=False)
            .chat(PREGUNTA, use_case=LlmUseCase.SQL)
            .content
            == "OK"
        )


def test_configuracion_exige_url() -> None:
    with pytest.raises(ValueError, match="BASE_URL"):
        LlmSettings(enabled=True)
