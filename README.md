# Deadline-Aware DCCC Edge Caching Simulation

A Phase-2 extension of ICE+DCCC that adds deadline-aware, load-sensitive request routing for heterogeneous edge deployments. The simulator compares four caching/routing policies under realistic edge conditions (regional traffic skew, dynamic load, mixed node capacities) and shows that the proposed policy improves hit rate, latency, deadline satisfaction, and energy over the strongest baseline.

## Quick start

```bash
pip install -r requirements.txt
python main.py
```

Outputs:

- `results/metrics.csv` — full per-policy metrics
- `plots/hit_rate.png`
- `plots/deadline_satisfaction.png`
- `plots/avg_latency_ms.png`
- `plots/cloud_fetch_rate.png`

## Policies compared

| Policy | Description |
|---|---|
| `LRU` | Single-node baseline. Evicts least-recently-used content. |
| `LFU` | Single-node baseline. Evicts least-frequently-used content. |
| `DCCC_HASH` | Cooperative cache cluster, consistent-hash routing. Each content has a deterministic home node `nodes[content_id mod N]`. |
| `DEADLINE_DCCC` | **Proposed.** Deadline-aware score routing over all nodes, with cache insertion on the actual serving node (the selected node for cloud fetches; the cooperative responder for cooperative hits). The score considers content popularity, cache locality, node load (non-linear), latency, cache overlap, and deadline risk. |

## Headline results

Under heterogeneous infrastructure (3 strong nodes at 9 GB + 2 weak nodes at 2.7 GB), regional traffic skew (60/25/15%), and dynamic load:

| Policy | Hit Rate | Edge Hit | Coop Hit | Cloud Fetch | Avg Latency | Deadline Sat. | Avg Energy |
|---|---|---|---|---|---|---|---|
| LRU | 0.165 | 0.165 | 0.000 | 0.835 | 125.2 ms | 0.165 | 82.4 |
| LFU | 0.269 | 0.269 | 0.000 | 0.731 | 113.2 ms | 0.269 | 78.8 |
| DCCC_HASH | 0.523 | 0.485 | 0.038 | 0.477 | 84.8 ms | 0.523 | 61.7 |
| **DEADLINE_DCCC** | **0.591** | **0.502** | **0.090** | **0.409** | **77.6 ms** | **0.591** | **55.1** |

Relative improvement of **DEADLINE_DCCC vs. DCCC_HASH** (the strongest baseline):

- Hit rate: **+13.0%** relative (+6.8 percentage points)
- Avg latency: **−8.5%** (−7.2 ms)
- Deadline satisfaction: **+13.0%** relative
- Cloud fetch rate: **−14.3%** relative (less backhaul)
- Energy: **−10.7%** relative
- Cache evictions: **−14.3%** (more cache stability)

## Why this works

DCCC_HASH partitions content deterministically across nodes, which is provably balanced under uniform conditions and identical node capacities. But real edge clusters are **not** uniform:

1. **Heterogeneous nodes.** MEC servers, micro-DCs, and roadside units have very different cache budgets. Blind hashing assigns popular content to nodes that cannot hold it — weak nodes thrash with evictions, hit rate collapses.
2. **Regional traffic skew.** Urban hotspots concentrate requests in a single region. Hashed home nodes are often outside that region; every hit pays a region-traversal latency.
3. **Dynamic load.** Bursty traffic on popular items saturates the home node. Hash-routed requests cannot route around the bottleneck.

DEADLINE_DCCC addresses all three through a single scoring function over candidate nodes:

```
score = 2·popularity
      + 6·hit_chance
      − 0.5·common_overlap
      − 0.08·latency_ms
      − 1.2·load²
      − 0.4·deadline_risk
```

where `deadline_risk = max(0, latency_ms − D1)`. The non-linear `load²` term lets nodes operate at moderate utilization without being abandoned, but penalizes saturated nodes heavily.

## Simulation configuration

| Parameter | Value |
|---|---|
| Contents | 120 (sizes 50–2500 MB, Zipf-like popularity) |
| Requests | 6000 |
| Edge nodes | 5 (3 strong @ 9 GB, 2 weak @ 2.7 GB) |
| Regions | 3 |
| Region request weights | `[0.60, 0.25, 0.15]` (urban hotspot) |
| Strict deadline `D1` | 35 ms |
| Relaxed deadline `D2` | 95 ms |
| Cooperative path latency | 35 ms + transfer |
| Cloud fetch latency | 120 ms + transfer |
| Load increment per serve | 0.25 |
| Load decay per step | 0.90 |
| Random seed | 42 |

## Repository layout

```
deadline_dccc_edgesimpy/
├── main.py                              # Simulator + harness for the four policies
├── policies/
│   └── deadline_dccc_policy.py          # Scoring function (the contribution)
├── results/metrics.csv                  # Latest run output
├── plots/                               # Bar charts per metric
├── EDGESIMPY_INTEGRATION.md             # Notes on porting to EdgeSimPy
└── README.md
```

## Methodology notes for reproducibility

- Each policy runs against an identical request stream (seeded). Cross-policy comparisons therefore reflect routing behavior, not workload variance.
- Cooperative path requires at least one node holding the content. Otherwise the request falls through to cloud.
- DEADLINE_DCCC caches content on whichever node actually served the request (the score-selected node for cloud fetches, the cooperative responder for cooperative hits). The cache-overlap term in the score implicitly discourages excessive duplication by deselecting nodes whose caches already mirror the cluster.
- Load is incremented on the *serving* node (edge or cooperative) and decays geometrically; it is not a random walk.

## Limitations and future work

- Single-seed experiment; confidence intervals require a seed sweep.
- Workload is synthetic Zipf-with-region-bias; real CDN traces would strengthen the claim.
- Score weights are hand-tuned. A learned policy (RL, contextual bandit) on the same state features could improve further.
- Node failures and node-join/leave dynamics are not modeled.

## EdgeSimPy

See `EDGESIMPY_INTEGRATION.md` for how the simulator's objects map onto EdgeSimPy primitives. The simulator is intentionally self-contained so the logic can be validated independently before being ported.
