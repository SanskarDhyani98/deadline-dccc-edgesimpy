# EdgeSimPy Integration Notes

EdgeSimPy is a Python-based simulator for resource-management policies in edge computing. It provides abstractions such as edge servers, network devices, applications, user mobility, and power models.

Use this project in two stages.

## Stage 1: Self-contained logic validation

```bash
python main.py
```

This validates the caching and routing logic under heterogeneous nodes, regional traffic skew, and dynamic load. Inspect `results/metrics.csv` and `plots/*.png`.

## Stage 2: Port to EdgeSimPy

### Object mapping

| This project | EdgeSimPy |
|---|---|
| `EdgeNode` | `EdgeServer` |
| `EdgeNode.cache_capacity_mb` | `EdgeServer.disk` (or a dedicated `cache_capacity` attribute) |
| `EdgeNode.load` | derived from `EdgeServer.cpu_demand / EdgeServer.cpu` |
| `Content` | custom application/content metadata attached to a `Service` or `Application` |
| `user_region` | base-station / `BaseStation` location attribute |
| `edge_latency_ms()` | EdgeSimPy network topology path delay + transfer-time model |
| `deadline_aware_score()` | custom resource-management policy registered via the policy hook |
| cooperative lookup | scan candidate edge servers or use a routing table |
| cloud fetch | remote cloud/backend source modeled as a high-latency `Service` |

### Policy skeleton

Register a function as the custom resource-management policy. Inside it:

```python
from policies.deadline_dccc_policy import deadline_aware_score, newton_popularity

D1_MS = 35
D2_MS = 95

def deadline_dccc_policy(parameters):
    for user_request in active_requests():
        content = user_request.content
        user_region = user_request.user.base_station.region

        popularity = newton_popularity(
            content,
            time_step=current_step(),
            request_count=request_counts[content.id],
        )

        # 1. Score all edge servers and pick the best for serving.
        candidate_servers = EdgeServer.all()
        best_server = max(
            candidate_servers,
            key=lambda s: deadline_aware_score(
                node=s,
                content=content,
                user_region=user_region,
                popularity=popularity,
                latency_ms=path_delay(user_request.user, s, content),
                d1_ms=D1_MS,
                common_overlap=overlap_ratio(s, candidate_servers),
            ),
        )

        # 2. Route the request.
        if content in best_server.cache and path_delay(...) <= D1_MS:
            serve_from_edge(best_server, user_request)
        elif (coop := find_cooperative_server(content)) and coop_latency(coop) <= D2_MS:
            serve_from_cooperative(coop, user_request)
        else:
            fetch_from_cloud(user_request)

        # 3. Cache the content on whichever server actually served the request.
        cache_target = coop if hit_type == "cooperative" else best_server
        run_ice_style_cache_update(cache_target, content, popularity)
```

### Design rationale

The contribution is a single deadline-aware **routing score** combined with a **serve-then-cache** insertion rule:

- **Routing** evaluates every edge server with the deadline-aware score and picks the best. The score weights cache locality strongly (so hot nodes are not abandoned for trivial load), but penalises saturated nodes non-linearly (so `load²` dominates only near capacity).
- **Insertion** caches on whichever server actually served the request. Combined with the negative `common_overlap` term in the score, the cluster naturally settles into a soft partitioning: nodes accumulate the content their region requests, and excessive duplication is implicitly discouraged because high-overlap nodes lose score points.

This avoids the trap of either extreme: strict hashing (DCCC_HASH) breaks under heterogeneous capacity; greedy per-request placement (naive replication) destroys effective cache size through duplication.

### Modeling load in EdgeSimPy

The reference simulator increments `node.load` by `0.25` on every served request and decays by `0.90` per step. In EdgeSimPy, derive an equivalent signal from the resource utilization of the `EdgeServer` — e.g., `cpu_demand / cpu_capacity` — and feed it into the score's `node.load` slot. The non-linear `load²` term in the score makes saturation kick in sharply, so the load metric does not need to be perfectly calibrated.

### Modeling heterogeneity

Set `EdgeServer.disk` (cache capacity) per server based on the device class — MEC server, micro-DC, roadside unit, etc. The reference simulator uses a 3-strong / 2-weak split (9 GB and 2.7 GB). Real deployments will have more diverse profiles; the policy generalizes because the scorer routes by latency and load, not by capacity directly. Servers that thrash on evictions will see higher latency (cache miss → cooperative or cloud) and lower hit_chance, naturally being deselected.

### Validation checklist when porting

- [ ] Confirm `path_delay` includes transfer time, queuing/load delay, and region traversal.
- [ ] Confirm the `D1` strict deadline value matches your application class (the reference value 35 ms targets latency-sensitive media; tune for AR/VR or industrial control workloads).
- [ ] Confirm the cooperative path returns at most one server (the best by latency) and falls through to cloud if `D2` is violated.
- [ ] Confirm cache eviction in EdgeSimPy uses the ICE-style `popularity * log1p(size)` reward.
- [ ] Re-tune the six score weights if your workload differs substantially from the synthetic Zipf-with-region-bias used here.
