"""Consumer routing configuration."""

import json
import os
from dataclasses import dataclass


@dataclass
class Route:
    event_type: str
    job_ids: list[int]
    consumer: str
    action: str

    def matches(self, event_type: str, job_id: int) -> bool:
        if self.event_type != event_type:
            return False
        if self.job_ids and job_id not in self.job_ids:
            return False
        return True


def load_routes() -> list[Route]:
    raw = os.environ.get("CONSUMER_CONFIG", '{"routes": []}')
    data = json.loads(raw)
    return [Route(**r) for r in data["routes"]]
