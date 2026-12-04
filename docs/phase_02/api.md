# Phase 2 service API

- `GET/POST /api/v1/memory`, `POST /api/v1/memory/search`, `POST /api/v1/memory/{id}/invalidate`
- `GET /api/v1/episodes`, `POST /api/v1/memory/consolidate`
- `GET/POST /api/v1/knowledge`
- `GET/POST /api/v1/procedures`, `POST /api/v1/procedures/{id}/status`
- `GET /api/v1/social/relationships`, `GET /api/v1/social/interactions`
- `POST /api/v1/social/interactions/{debate|negotiation|coalition|knowledge_share|conflict_resolution}`
- `POST /api/v1/social/vote`, `GET /api/v1/social/coalitions`

Private records are returned only to their owner in agent-filtered retrieval. Shared team/ecosystem records are retrievable by agents. Every persistent memory must provide provenance. Knowledge contradictions are kept as separate disputed records, never silently overwritten.
The knowledge list endpoint accepts an optional `agent_id` query parameter. With no agent ID, it returns only team/ecosystem facts. With a registered agent ID, it returns those shared facts plus private facts owned by that agent. Unknown agent IDs return 404; another agent's private facts are never returned.
