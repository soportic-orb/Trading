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
