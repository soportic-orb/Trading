"""Client de Claude amb sortida estructurada. Si el model declina o falla, es llança
`LLMUnavailable` i el motor no opera."""

import logging
from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMUnavailable(RuntimeError):
    """El model ha declinat, ha fallat o no ha retornat una sortida vàlida."""


class LLM(Protocol):
    model: str

    def parse(self, *, system: str, user: str, output_model: type[T]) -> T: ...


class ChatLLM(Protocol):
    model: str

    def chat(self, *, system: str, messages: list[dict[str, str]]) -> str: ...


class ClaudeLLM:
    def __init__(
        self,
        model: str = "claude-opus-5-5",
        effort: str = "medium",
        max_tokens: int = 16000,
        client: anthropic.Anthropic | None = None,
    ):
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.client = client or anthropic.Anthropic()

    def chat(self, *, system: str, messages: list[dict[str, str]]) -> str:
        """Conversa de text lliure (xat de l'app). `messages`: [{"role": "user"|"assistant", "content": ...}]."""
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=messages,  # type: ignore[arg-type]
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort},  # type: ignore[typeddict-item]
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable(f"Sense connexió amb l'API de Claude: {exc}") from exc
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable(f"Límit de peticions de l'API de Claude: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMUnavailable(f"Error de l'API de Claude ({exc.status_code}): {exc.message}") from exc

        if response.stop_reason == "refusal":
            raise LLMUnavailable("El model ha declinat respondre.")
        text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", None) == "text").strip()
        if not text:
            raise LLMUnavailable("El model no ha retornat cap resposta.")
        if response.stop_reason == "max_tokens":
            text += "\n\n[Resposta tallada per llargària.]"
        return text

    def parse(self, *, system: str, user: str, output_model: type[T]) -> T:
        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort},  # type: ignore[typeddict-item]
                betas=[FALLBACK_BETA],
                fallbacks="default",
                output_format=output_model,
            )
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable(f"Sense connexió amb l'API de Claude: {exc}") from exc
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable(f"Límit de peticions de l'API de Claude: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMUnavailable(f"Error de l'API de Claude ({exc.status_code}): {exc.message}") from exc

        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None) if response.stop_details else None
            raise LLMUnavailable(f"El model ha declinat la petició (categoria: {category}).")
        if response.stop_reason == "max_tokens":
            raise LLMUnavailable("La resposta s'ha tallat per max_tokens.")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMUnavailable("El model no ha retornat una sortida estructurada vàlida.")
        return parsed
