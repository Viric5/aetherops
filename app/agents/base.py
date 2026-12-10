from dataclasses import dataclass, field
import json
from typing import Any

import httpx

from app.llm import LLMClient, llm
from app.config import settings
from app.tools.base import Tool

@dataclass
class AgentContext:
    workflow_id: int
    order_id: int
    data: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)

@dataclass
class AgentResult:
    status: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)

class Agent:
    name = "base"
    instructions = ""
    permissions: set[str] = set()
    tools: list[Tool] = []

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or llm

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        raise NotImplementedError

    async def summarize(self, result: AgentResult) -> tuple[str, str]:
        fallback = result.message
        if not settings.llm_enabled or not settings.llm_api_key.strip():
            return fallback, "deterministic"
        prompt_data = json.dumps(result.data, default=str, separators=(",", ":"))[:3000]
        try:
            summary = await self.llm.chat(
                system=(
                    "Напиши краткое резюме операционного решения на русском, не более 18 слов. "
                    "Укажи решение и важное число. Не добавляй факты, которых нет во входных данных."
                ),
                user=f"Агент: {self.name}; статус: {result.status}; результат: {result.message}; данные: {prompt_data}",
            )
            return summary.strip().replace("\n", " "), "llm"
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return fallback, "deterministic"

    def status(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "instructions": self.instructions,
            "permissions": sorted(self.permissions),
            "tools": [tool.name for tool in self.tools],
        }
