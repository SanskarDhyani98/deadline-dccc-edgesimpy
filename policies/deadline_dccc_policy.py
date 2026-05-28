import math


def newton_popularity(content, time_step, request_count, cooling_lambda=0.0004):
    """
    Newton-cooling-inspired content popularity.
    Popularity decays with time but increases with request frequency.
    """
    request_impact = request_count / 20.0
    return (content.base_popularity + request_impact) * math.exp(-cooling_lambda * time_step)


def deadline_aware_score(node, content, user_region, popularity, latency_ms, d1_ms, common_overlap):
    """
    Deadline-aware DCCC node-selection score.

    Higher score = better node to serve the request.
    """
    hit_chance = 1.0 if node.has_content(content.content_id) else min(0.5, popularity)
    deadline_risk = max(0.0, latency_ms - d1_ms)

    return (
        2.0 * popularity
        + 6.0 * hit_chance
        - 0.5 * common_overlap
        - 0.08 * latency_ms
        - 1.2 * (node.load ** 2)
        - 0.4 * deadline_risk
    )
