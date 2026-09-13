import json
from app.domain.models import AgentEvent

async def log_event(session, workflow_id: int, agent: str, event_type: str, message: str, payload=None):
    session.add(AgentEvent(
        workflow_id=workflow_id,
        agent=agent,
        event_type=event_type,
        message=message,
        payload=json.dumps(payload, default=str) if payload is not None else None,
    ))
    await session.flush()
