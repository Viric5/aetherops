from dataclasses import dataclass, field
import json
from typing import Any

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
        if not settings.llm_enabled:
            return fallback, "deterministic"
        prompt_data = json.dumps(result.data, default=str, separators=(",", ":"))[:3000]
        try:
            summary = await self.llm.chat(
                system=(
                    "Write one concise operations summary in plain English. "
                    "Use at most 18 words. State what was decided and include the most important number. "
                    "Do not introduce facts that are not in the input."
                ),
                user=f"Agent: {self.name}; status: {result.status}; result: {result.message}; data: {prompt_data}",
            )
            return summary.strip().replace("\n", " "), "llm"
        except Exception:
            return fallback, "deterministic"

    def status(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "instructions": self.instructions,
            "permissions": sorted(self.permissions),
            "tools": [tool.name for tool in self.tools],
        }
