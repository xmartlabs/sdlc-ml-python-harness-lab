# ADR-0107: A pooled gateway alias is its own arm

## Status

Accepted, 2026-12-10.

## Context

The gateway now serves Bonsai 27B from two LAN hosts with identical weights and
load settings: svr-win-1 (`192.168.0.223`) and svr-ubt-1 (`192.168.0.155`). It
exposes three names for it:

- `lmstudio-bonsai-27b-svr-win-1` and `lmstudio-bonsai-27b-svr-ubt-1`, each
  pinned to one host, for comparing the machines;
- `lmstudio-bonsai-27b`, a LiteLLM pool of both, failing over from svr-win-1
  (`order: 1`) to svr-ubt-1 (`order: 2`), for redundancy.

LiteLLM's `/model/info` lists one row per deployment, so the pool appears twice
under one name. `fetch_gateway_routing` kept whichever row came last. That
attributed the pool to the failover host, and, when the gateway lacks the
failover host's variable, made the run form report the pool as "declares no
api_base" and hide it. The alias merge of ADR-0020 also had nothing that told a
pool apart from a card pinned to the same host and sampling.

## Decision

- A pooled alias is described by the deployment LiteLLM tries first: the lowest
  `order`, first listed among equals. Its `api_base` is where requests actually
  go, and that is what the host guard, context-window detection and reachability
  checks read.
- Its routing entry carries `deployments` (the row count), and `routing_key`
  folds a pool marker into the identity. A pool never merges with a pinned card,
  even with the same target, host and sampling: either of its hosts may answer.
- `order` joins the non-behavioural parameters. It ranks deployments; it does not
  change how the model answers.
- The run form never marks a pool unreachable. Its first host being down is the
  case the pool exists for: LiteLLM fails over and the next host answers. Only the
  pinned card of the down host is flagged; the pool keeps its place in the menu.

## Consequences

- Comparing hosts uses the pinned cards. A run on the pool records the pool's
  name, not the host that answered it; LiteLLM reports that per request in the
  `x-litellm-model-api-base` response header, which the lab does not capture.
- The host guard sees a pool only on its first host. A tuning action on the
  failover host does not warn about runs on the pool, which only reach that host
  after the first one fails.
- Runs before 2026-12-10 on `gateway/lmstudio-bonsai-27b` were all served by
  svr-win-1; later ones may have failed over to svr-ubt-1.

## Alternatives considered

- **Balance the pool instead of failing over.** An agent session would alternate
  hosts between turns, and each host would recompute the whole prompt, because its
  prompt cache only holds what that host has seen.
- **Describe a pool by all its hosts.** It would be more accurate for the host
  guard, but every consumer of the routing entry expects one `api_base`. That
  cost is not worth it while pools only fail over.
