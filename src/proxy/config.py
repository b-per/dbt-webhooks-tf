"""Consumer routing configuration."""

import json
import logging
import os
from dataclasses import dataclass, fields

logger = logging.getLogger(__name__)


@dataclass
class Route:
    event_type: str
    job_ids: list[int]
    consumer: str
    action: str

    def matches(self, event_type: str, job_id: int | None) -> bool:
        if self.event_type != event_type:
            return False
        if self.job_ids and job_id not in self.job_ids:
            return False
        return True


def load_routes() -> list[Route]:
    raw = os.environ.get("CONSUMER_CONFIG", '{"routes": []}')
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.exception("CONSUMER_CONFIG is not valid JSON; routing nothing")
        return []

    known = {f.name for f in fields(Route)}
    routes = []
    for entry in data.get("routes", []):
        unknown = set(entry) - known
        if unknown:
            # Tolerate additive config so a newer Terraform module version does
            # not hard-fail an older proxy build.
            logger.warning("Ignoring unknown route keys: %s", sorted(unknown))
        try:
            routes.append(Route(**{k: v for k, v in entry.items() if k in known}))
        except TypeError:
            logger.exception("Skipping malformed route entry: %s", entry)
    return routes
