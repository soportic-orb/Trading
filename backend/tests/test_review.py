"""Autoavaluació setmanal: propostes validades i aplicades només amb l'aprovació de l'usuari."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from inversio.agents.schemas import ProposedChange, WeeklyReviewOutput
from inversio.api.app import create_app
from inversio.models import ChangeProposal, UniverseAsset, WeeklyReview
from inversio.review import REVIEW_SYSTEM, WeeklyReviewer
from tests.fakes import buy

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


def change(kind: str, **kw) -> ProposedChange:  # type: ignore[no-untyped-def]
    base = {"field": None, "new_value": None, "symbol": None, "asset_class": None, "enabled": None, "text": None}
    return ProposedChange(kind=kind, rationale="Evidència de la setmana", **(base | kw))  # type: ignore[arg-type]


PROPOSALS = [
    change("risk_limit", field="min_confidence", new_value=0.7),  # endureix
    change("risk_limit", field="max_position_pct", new_value=15),  # afluixa
    change("risk_limit", field="avoid_wash_sale", new_value=0),  # no permès
    change("universe", symbol="sol/eur", asset_class="crypto", enabled=True),
    change("lesson", text="Evita comprar just abans de resultats trimestrals."),
]


@pytest.fixture
def reviewer(engine, llm):  # type: ignore[no-untyped-def]
    llm.review = WeeklyReviewOutput(summary="Setmana amb poques operacions.", went_well=["Stops respectats"],
                                    went_wrong=["Massa rebuigs per confiança"], proposals=PROPOSALS)
    return WeeklyReviewer(engine, llm, "fake")


@pytest.fixture
def client(engine, reviewer):  # type: ignore[no-untyped-def]
    with TestClient(create_app(engine, TOKEN, reviewer=reviewer)) as c:
        yield c


def proposals(engine) -> list[ChangeProposal]:  # type: ignore[no-untyped-def]
    with engine.sf() as s:
        return list(s.scalars(select(ChangeProposal).order_by(ChangeProposal.id)))


def test_review_stores_validated_proposals(engine, llm, reviewer, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    with engine.sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "AAPL"
    llm.decision = buy()
    engine.run_cycle("stock")
    clock.now += timedelta(days=1)
    review_id = reviewer.run()

    call = llm.calls[-1]
    assert call["model"] == "WeeklyReviewOutput" and call["system"] == REVIEW_SYSTEM
    assert '<dades font="estadistiques_setmana">' in call["user"]
    with engine.sf() as s:
        r = s.get(WeeklyReview, review_id)
        assert r.summary and r.error is None
        assert r.stats["decisions"]["total"] == 1
        assert r.stats["operacions_executades"]["total"] == 1
    ps = proposals(engine)
    assert [p.status for p in ps] == ["pending", "pending", "invalid", "pending", "pending"]
    assert ps[0].payload == {"field": "min_confidence", "old_value": 0.6, "new_value": 0.7, "loosens": False}
    assert ps[1].payload["loosens"] is True
    assert ps[3].payload == {"symbol": "SOL/EUR", "asset_class": "crypto", "enabled": True}
    assert any("4 propostes" in b for _, b, _ in notifier.sent)
    # Res no s'aplica sense aprovació.
    with engine.sf() as s:
        assert engine.limits(s).min_confidence == 0.6


def test_review_without_model_stores_error(engine, llm, reviewer) -> None:  # type: ignore[no-untyped-def]
    llm.fail = True
    review_id = reviewer.run()
    with engine.sf() as s:
        assert "no disponible" in s.get(WeeklyReview, review_id).error
    assert proposals(engine) == []


def test_approve_flow_via_api(client, engine, reviewer) -> None:  # type: ignore[no-untyped-def]
    review_id = reviewer.run()
    detail = client.get(f"/reviews/{review_id}", headers=H).json()
    assert detail["summary"] and len(detail["proposals"]) == 5
    listed = client.get("/reviews", headers=H).json()[0]
    assert listed["pending_proposals"] == 4
    assert client.get("/status", headers=H).json()["pending_proposals"] == 4
    tighten, loosen, invalid, universe, lesson = [p["id"] for p in detail["proposals"]]

    # Endurir: immediat.
    r = client.post(f"/proposals/{tighten}/approve", headers=H, json={})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert client.get("/risk-limits", headers=H).json()["min_confidence"] == 0.7

    # Afluixar: 409 sense confirmació; amb confirm (Face ID) s'aplica.
    r = client.post(f"/proposals/{loosen}/approve", headers=H, json={})
    assert r.status_code == 409 and r.json()["detail"]["loosened"] == ["max_position_pct"]
    assert client.get("/risk-limits", headers=H).json()["max_position_pct"] == 10
    assert client.post(f"/proposals/{loosen}/approve", headers=H, json={"confirm": True}).status_code == 200
    assert client.get("/risk-limits", headers=H).json()["max_position_pct"] == 15

    # Una proposta no vàlida no es pot aprovar; una de resolta, tampoc dues vegades.
    assert client.post(f"/proposals/{invalid}/approve", headers=H, json={"confirm": True}).status_code == 422
    assert client.post(f"/proposals/{tighten}/approve", headers=H, json={}).status_code == 422

    # Univers.
    assert client.post(f"/proposals/{universe}/approve", headers=H, json={}).status_code == 200
    syms = {a["symbol"]: a for a in client.get("/universe", headers=H).json()}
    assert syms["SOL/EUR"]["enabled"] is True and syms["SOL/EUR"]["asset_class"] == "crypto"

    # Rebutjar i retirar.
    assert client.post(f"/proposals/{lesson}/reject", headers=H).json()["status"] == "rejected"
    assert client.post(f"/proposals/{lesson}/revoke", headers=H).status_code == 422
    assert client.get("/proposals", headers=H).json() == []
    assert client.post("/proposals/999/approve", headers=H, json={}).status_code == 404


def test_approved_lesson_reaches_decider_until_revoked(client, engine, llm, reviewer) -> None:  # type: ignore[no-untyped-def]
    reviewer.run()
    lesson = next(p for p in proposals(engine) if p.kind == "lesson")
    assert client.post(f"/proposals/{lesson.id}/approve", headers=H, json={}).status_code == 200
    with engine.sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "AAPL"

    def decider_prompt() -> str:
        engine.run_cycle("stock")
        return next(c["user"] for c in reversed(llm.calls) if c["model"] == "TradeDecision")

    prompt = decider_prompt()
    assert '<dades font="llicons_aprovades">' in prompt and "resultats trimestrals" in prompt
    assert client.post(f"/proposals/{lesson.id}/revoke", headers=H).json()["status"] == "revoked"
    assert "llicons_aprovades" not in decider_prompt()


def test_run_review_endpoint(client) -> None:  # type: ignore[no-untyped-def]
    assert client.post("/reviews/run", headers=H).status_code == 202
    client.app.state.last_review.result(timeout=10)
    assert len(client.get("/reviews", headers=H).json()) == 1


def test_run_review_unavailable_without_reviewer(engine) -> None:  # type: ignore[no-untyped-def]
    with TestClient(create_app(engine, TOKEN)) as c:
        assert c.post("/reviews/run", headers=H).status_code == 503


def test_proposals_capped_and_range_checked(engine, llm, reviewer) -> None:  # type: ignore[no-untyped-def]
    llm.review.proposals = [change("risk_limit", field="max_drawdown_pct", new_value=500)] + [
        change("lesson", text=f"Lliçó {i}") for i in range(10)
    ]
    reviewer.run()
    ps = proposals(engine)
    assert len(ps) == 5
    assert ps[0].status == "invalid" and "rang" in ps[0].status_note
