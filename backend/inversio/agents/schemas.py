"""Sortides estructurades dels agents."""

from typing import Literal

from pydantic import BaseModel, Field


class AnalystReport(BaseModel):
    signal: Literal["bullish", "neutral", "bearish"]
    score: float = Field(description="De -1 (molt negatiu) a 1 (molt positiu)")
    confidence: float = Field(description="De 0 a 1")
    summary: str = Field(description="Resum del raonament, 2-4 frases")
    key_points: list[str]
    risks: list[str]


class TradeDecision(BaseModel):
    action: Literal["buy", "sell", "hold"]
    confidence: float = Field(description="De 0 a 1")
    position_size_pct: float = Field(
        description="Percentatge del patrimoni total que hauria de representar aquest actiu després de l'operació"
    )
    stop_loss_pct: float = Field(description="Distància del stop-loss per sota del preu d'entrada, en %")
    target_pct: float = Field(description="Objectiu de benefici per sobre del preu d'entrada, en %")
    horizon_days: int = Field(description="Horitzó previst en dies (swing trading: de 2 a 40)")
    rationale: str = Field(description="Justificació de la decisió que integra els informes dels analistes")


class ProposedChange(BaseModel):
    """Canvi proposat per l'autoavaluació. Es valida de manera determinista i l'usuari l'aprova."""

    kind: Literal["risk_limit", "universe", "lesson"]
    field: str | None = Field(description="Només risk_limit: nom exacte del límit a canviar")
    new_value: float | None = Field(description="Només risk_limit: nou valor del límit")
    symbol: str | None = Field(description="Només universe: símbol (p. ex. MSFT o SOL/EUR)")
    asset_class: Literal["stock", "etf", "crypto"] | None = Field(description="Només universe")
    enabled: bool | None = Field(description="Només universe: true per afegir/activar, false per desactivar")
    text: str | None = Field(description="Només lesson: criteri breu i general per al decisor (màx. 300 caràcters)")
    rationale: str = Field(description="Per què es proposa, amb l'evidència de les dades")


class WeeklyReviewOutput(BaseModel):
    summary: str = Field(description="Resum honest de la setmana, 3-6 frases")
    went_well: list[str]
    went_wrong: list[str]
    proposals: list[ProposedChange] = Field(description="Com a màxim 5 propostes; cap si no hi ha prou evidència")
