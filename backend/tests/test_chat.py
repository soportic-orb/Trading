"""Xat de l'app: tutor només de lectura amb el context de la cartera dins de <dades>."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from inversio.api.app import create_app
from inversio.chat import CHAT_SYSTEM, ChatService, _alternate
from inversio.models import ChatMessage, UniverseAsset
from tests.fakes import buy

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(engine, llm):  # type: ignore[no-untyped-def]
    with TestClient(create_app(engine, TOKEN, chat=ChatService(engine, llm))) as c:
        yield c


def test_chat_with_portfolio_context(client, engine, llm) -> None:  # type: ignore[no-untyped-def]
    with engine.sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "AAPL"
    llm.decision = buy()
    engine.run_cycle("stock")

    r = client.post("/chat", headers=H, json={"message": "Per què el bot ha comprat AAPL?"})
    assert r.status_code == 200
    body = r.json()
    assert body["message"]["role"] == "assistant" and "stop-loss" in body["message"]["content"]

    call = llm.chat_calls[-1]
    assert call["system"] == CHAT_SYSTEM and "només de lectura" in CHAT_SYSTEM
    [msg] = call["messages"]
    assert msg["role"] == "user"
    assert '<dades font="context_inversio">' in msg["content"]
    assert '"simbol": "AAPL"' in msg["content"] and "Tendència alcista" in msg["content"]
    assert msg["content"].endswith("Per què el bot ha comprat AAPL?")

    conv = client.get(f"/chat/conversations/{body['conversation_id']}", headers=H).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    # La pregunta es desa sense el context.
    assert conv["messages"][0]["content"] == "Per què el bot ha comprat AAPL?"
    assert conv["title"] == "Per què el bot ha comprat AAPL?"


def test_history_is_sent_and_context_only_on_last_turn(client, llm) -> None:  # type: ignore[no-untyped-def]
    conv_id = client.post("/chat", headers=H, json={"message": "Què és un ETF?"}).json()["conversation_id"]
    client.post("/chat", headers=H, json={"conversation_id": conv_id, "message": "I un stop-loss?"})
    msgs = llm.chat_calls[-1]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[0]["content"] == "Què és un ETF?"
    assert "context_inversio" in msgs[2]["content"]
    assert [c["id"] for c in client.get("/chat/conversations", headers=H).json()] == [conv_id]


def test_model_unavailable_keeps_question(client, engine, llm) -> None:  # type: ignore[no-untyped-def]
    llm.fail = True
    r = client.post("/chat", headers=H, json={"message": "Hola"})
    assert r.status_code == 503
    conv_id = r.json()["detail"]["conversation_id"]
    with engine.sf() as s:
        assert [m.role for m in s.scalars(select(ChatMessage))] == ["user"]
    llm.fail = False
    client.post("/chat", headers=H, json={"conversation_id": conv_id, "message": "Ara sí?"})
    # Les dues preguntes seguides s'ajunten en un sol torn d'usuari.
    msgs = llm.chat_calls[-1]["messages"]
    assert len(msgs) == 1 and msgs[0]["content"].startswith("Hola")


def test_validation_delete_and_unavailable(client, engine) -> None:  # type: ignore[no-untyped-def]
    assert client.post("/chat", headers=H, json={"message": ""}).status_code == 422
    assert client.post("/chat", headers=H, json={"message": "   "}).status_code == 422
    assert client.post("/chat", headers=H, json={"message": "x" * 5000}).status_code == 422
    assert client.post("/chat", headers=H, json={"conversation_id": 99, "message": "x"}).status_code == 404
    conv_id = client.post("/chat", headers=H, json={"message": "Hola"}).json()["conversation_id"]
    assert client.delete(f"/chat/conversations/{conv_id}", headers=H).status_code == 204
    assert client.get(f"/chat/conversations/{conv_id}", headers=H).status_code == 404
    with engine.sf() as s:
        assert list(s.scalars(select(ChatMessage))) == []
    with TestClient(create_app(engine, TOKEN)) as c:
        assert c.post("/chat", headers=H, json={"message": "Hola"}).status_code == 503
    assert client.post("/chat", json={"message": "Hola"}).status_code == 401


def test_alternate_merges_and_starts_with_user() -> None:
    out = _alternate([
        {"role": "assistant", "content": "a"},
        {"role": "user", "content": "1"},
        {"role": "user", "content": "2"},
        {"role": "assistant", "content": "b"},
    ])
    assert out == [{"role": "user", "content": "1\n\n2"}, {"role": "assistant", "content": "b"}]
