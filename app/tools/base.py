from typing import Any


class Tool:
    name = "base"
    description = ""

    async def execute(self, **kwargs: Any) -> Any:
        raise NotImplementedError
