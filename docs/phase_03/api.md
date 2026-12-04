# Phase 3 simulation API

World lifecycle and simulation endpoints are exposed by `backend/main.py`: create/list/inspect worlds, start/pause/stop, submit actions, advance ticks, inspect event history and restore snapshots. The engine also exposes the following service operations for API integration:

- `WorldEngine.proposals(world_id, open_only=False)` to inspect governance proposals and vote status.
- `WorldEngine.spawn_agent(world_id, occupation, resources, goals, needs, traits)` to add a population member under configured capacity and set its initial policy profile.
- `WorldEngine.retire_agent(world_id, agent_id, reason)` and the `retire` tick action to end participation with an event record.
- `WorldEngine.migrate_community(world_id, agent_id, community_id)` to move an active world member while updating both memberships.
- `WorldEngine.replay(world_id, from_tick, to_tick)` to inspect the event interval; `restore` loads the matching persisted checkpoint.

World actions are persisted idempotently before resolution. Governance proposals are created by a tick action, voted by active world agents, and become institutions only after a majority of the active population votes yes. Current enforceable rule set: gather quota, resource tax, movement enabled/disabled, and trade enabled/disabled. Invalid rules are rejected.

When a tick has no submitted or pending actions, the engine uses a local seeded policy for each active profile. It scores unmet resource needs ahead of discretionary goals, then may choose knowledge sharing, cooperative trade, or exploration when the profile's goals and traits support them. Gather quantities are capped by the world and active institutional quota; policy trade requires a recipient with an unmet need; movement and trade are omitted when institutions prohibit them. `agent.action_selected` events include the action reason, matching goal, and need resource. No model provider or network call is used.

World metrics include cumulative resolved `action_counts`, `autonomous_action_count`, `goal_aligned_action_count`, mean stock-to-need satisfaction across active profiles, and the count of active agents with at least one unmet need. These describe policy behavior and resource state; they do not measure strategic quality or truth.
