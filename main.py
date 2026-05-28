import os
import math
import random
import statistics
from dataclasses import dataclass, field
from typing import Dict, List
import pandas as pd
import matplotlib.pyplot as plt

from policies.deadline_dccc_policy import newton_popularity, deadline_aware_score


RANDOM_SEED = 42
N_CONTENTS = 120
N_REQUESTS = 6000
N_EDGE_NODES = 5
N_REGIONS = 3
CACHE_CAPACITY_MB = 9000
D1_MS = 35
D2_MS = 95
LOAD_DECAY = 0.90
LOAD_PER_SERVE = 0.25
REGION_REQUEST_WEIGHTS = [0.60, 0.25, 0.15]
BASE_EDGE_LAT_MS = 8
COOP_LAT_MS = 35
CLOUD_LAT_MS = 120


@dataclass
class Content:
    content_id: int
    size_mb: int
    base_popularity: float
    region_bias: List[float]


@dataclass
class EdgeNode:
    node_id: int
    region: int
    cache_capacity_mb: int = CACHE_CAPACITY_MB
    cache: Dict[int, int] = field(default_factory=dict)
    used_mb: int = 0
    frequency: Dict[int, int] = field(default_factory=dict)
    last_access: Dict[int, int] = field(default_factory=dict)
    reward_score: Dict[int, float] = field(default_factory=dict)
    load: float = 0.0

    def has_content(self, content_id: int) -> bool:
        return content_id in self.cache

    def add_ice_style(self, content: Content, time_step: int, popularity: float) -> int:
        cid = content.content_id
        size = content.size_mb
        if cid in self.cache:
            self.last_access[cid] = time_step
            self.frequency[cid] = self.frequency.get(cid, 0) + 1
            self.reward_score[cid] = popularity * math.log1p(size)
            return 0
        evictions = 0
        while self.used_mb + size > self.cache_capacity_mb and self.cache:
            victim = min(self.cache.keys(), key=lambda x: self.reward_score.get(x, 0.0))
            self.used_mb -= self.cache[victim]
            self.cache.pop(victim, None)
            self.frequency.pop(victim, None)
            self.last_access.pop(victim, None)
            self.reward_score.pop(victim, None)
            evictions += 1
        if size <= self.cache_capacity_mb:
            self.cache[cid] = size
            self.used_mb += size
            self.frequency[cid] = self.frequency.get(cid, 0) + 1
            self.last_access[cid] = time_step
            self.reward_score[cid] = popularity * math.log1p(size)
        return evictions

    def add_lru(self, content: Content, time_step: int) -> int:
        cid = content.content_id
        size = content.size_mb
        if cid in self.cache:
            self.last_access[cid] = time_step
            return 0
        evictions = 0
        while self.used_mb + size > self.cache_capacity_mb and self.cache:
            victim = min(self.last_access.keys(), key=self.last_access.get)
            self.used_mb -= self.cache[victim]
            self.cache.pop(victim, None)
            self.last_access.pop(victim, None)
            evictions += 1
        if size <= self.cache_capacity_mb:
            self.cache[cid] = size
            self.used_mb += size
            self.last_access[cid] = time_step
        return evictions

    def add_lfu(self, content: Content, time_step: int) -> int:
        cid = content.content_id
        size = content.size_mb
        if cid in self.cache:
            self.frequency[cid] = self.frequency.get(cid, 0) + 1
            return 0
        evictions = 0
        while self.used_mb + size > self.cache_capacity_mb and self.cache:
            victim = min(self.cache.keys(), key=lambda x: self.frequency.get(x, 0))
            self.used_mb -= self.cache[victim]
            self.cache.pop(victim, None)
            self.frequency.pop(victim, None)
            evictions += 1
        if size <= self.cache_capacity_mb:
            self.cache[cid] = size
            self.used_mb += size
            self.frequency[cid] = 1
        return evictions


def weighted_choice(weights: List[float]) -> int:
    total = sum(weights)
    marker = random.random() * total
    cumulative = 0.0
    for index, weight in enumerate(weights):
        cumulative += weight
        if cumulative >= marker:
            return index
    return len(weights) - 1


def generate_contents() -> List[Content]:
    contents = []
    for cid in range(N_CONTENTS):
        size = random.randint(50, 2500)
        base_popularity = 1.0 / ((cid + 1) ** 0.85)
        region_bias = [random.random() for _ in range(N_REGIONS)]
        contents.append(Content(cid, size, base_popularity, region_bias))
    return contents


def edge_latency_ms(node: EdgeNode, content: Content, user_region: int) -> float:
    transfer_time = 0.012 * content.size_mb
    load_delay = 10.0 * node.load
    region_delay = abs(node.region - user_region) * 4.0
    return BASE_EDGE_LAT_MS + transfer_time + load_delay + region_delay


def common_overlap(node: EdgeNode, candidate_nodes: List[EdgeNode]) -> float:
    if not node.cache:
        return 0.0
    other_contents = set()
    for other in candidate_nodes:
        if other.node_id != node.node_id:
            other_contents.update(other.cache.keys())
    return len(set(node.cache.keys()).intersection(other_contents)) / max(1, len(node.cache))


def run_simulation(policy_name: str) -> dict:
    random.seed(RANDOM_SEED)
    contents = generate_contents()
    capacity_profile = [CACHE_CAPACITY_MB, CACHE_CAPACITY_MB, int(CACHE_CAPACITY_MB * 0.3), CACHE_CAPACITY_MB, int(CACHE_CAPACITY_MB * 0.3)]
    nodes = [EdgeNode(node_id=i, region=i % N_REGIONS, cache_capacity_mb=capacity_profile[i]) for i in range(N_EDGE_NODES)]
    request_counts = {content.content_id: 0 for content in contents}
    metrics = {
        "requests": 0,
        "edge_hits": 0,
        "cooperative_hits": 0,
        "cloud_fetches": 0,
        "deadline_satisfied": 0,
        "latencies": [],
        "energy_costs": [],
        "cache_evictions": 0,
        "serves_per_node": [0] * N_EDGE_NODES,
    }
    for time_step in range(N_REQUESTS):
        user_region = weighted_choice(REGION_REQUEST_WEIGHTS)
        weights = [
            content.base_popularity * (1 + 2.5 * content.region_bias[user_region])
            for content in contents
        ]
        content = contents[weighted_choice(weights)]
        request_counts[content.content_id] += 1
        popularity = newton_popularity(content, time_step, request_counts[content.content_id])
        for node in nodes:
            node.load *= LOAD_DECAY
        nearby_nodes = [node for node in nodes if node.region == user_region or random.random() < 0.35]
        if not nearby_nodes:
            nearby_nodes = [min(nodes, key=lambda n: abs(n.region - user_region))]
        if policy_name == "DCCC_HASH":
            selected_node = nodes[content.content_id % len(nodes)]
        elif policy_name == "DEADLINE_DCCC":
            scored_nodes = []
            for node in nodes:
                latency = edge_latency_ms(node, content, user_region)
                overlap = common_overlap(node, nodes)
                score = deadline_aware_score(
                    node=node,
                    content=content,
                    user_region=user_region,
                    popularity=popularity,
                    latency_ms=latency,
                    d1_ms=D1_MS,
                    common_overlap=overlap,
                )
                scored_nodes.append((score, node))
            selected_node = max(scored_nodes, key=lambda item: item[0])[1]
        else:
            selected_node = min(nearby_nodes, key=lambda n: edge_latency_ms(n, content, user_region))
        selected_latency = edge_latency_ms(selected_node, content, user_region)
        serving_node = selected_node
        if selected_node.has_content(content.content_id) and selected_latency <= D1_MS:
            latency = selected_latency
            hit_type = "edge"
            metrics["edge_hits"] += 1
        else:
            cooperative_candidates = [node for node in nodes if node.has_content(content.content_id)]
            if policy_name in ("DCCC_HASH", "DEADLINE_DCCC") and cooperative_candidates:
                best_coop_node = min(cooperative_candidates, key=lambda n: edge_latency_ms(n, content, user_region))
                cooperative_latency = COOP_LAT_MS + edge_latency_ms(best_coop_node, content, user_region) / 2.0
                if cooperative_latency <= D2_MS:
                    latency = cooperative_latency
                    hit_type = "cooperative"
                    serving_node = best_coop_node
                    metrics["cooperative_hits"] += 1
                else:
                    latency = CLOUD_LAT_MS + 0.025 * content.size_mb
                    hit_type = "cloud"
                    metrics["cloud_fetches"] += 1
            else:
                latency = CLOUD_LAT_MS + 0.025 * content.size_mb
                hit_type = "cloud"
                metrics["cloud_fetches"] += 1
        if policy_name == "LRU":
            metrics["cache_evictions"] += selected_node.add_lru(content, time_step)
        elif policy_name == "LFU":
            metrics["cache_evictions"] += selected_node.add_lfu(content, time_step)
        else:
            cache_target = serving_node if hit_type == "cooperative" else selected_node
            should_cache = hit_type != "edge" or popularity * math.log1p(content.size_mb) > 0.6
            if should_cache:
                metrics["cache_evictions"] += cache_target.add_ice_style(content, time_step, popularity)
        if hit_type != "cloud":
            serving_node.load = min(1.5, serving_node.load + LOAD_PER_SERVE)
            metrics["serves_per_node"][serving_node.node_id] += 1
        metrics["requests"] += 1
        deadline = D1_MS if hit_type == "edge" else D2_MS
        if latency <= deadline:
            metrics["deadline_satisfied"] += 1
        energy_factor = 0.02 if hit_type in ("edge", "cooperative") else 0.09
        metrics["latencies"].append(latency)
        metrics["energy_costs"].append(energy_factor * content.size_mb)
    total_hits = metrics["edge_hits"] + metrics["cooperative_hits"]
    serves = metrics["serves_per_node"]
    load_imbalance = (max(serves) / (statistics.mean(serves) + 1e-9)) if serves else 0.0
    sorted_latencies = sorted(metrics["latencies"])
    p95 = sorted_latencies[int(0.95 * len(sorted_latencies))]
    p99 = sorted_latencies[int(0.99 * len(sorted_latencies))]
    return {
        "Policy": policy_name,
        "Requests": metrics["requests"],
        "Hit Rate": total_hits / metrics["requests"],
        "Edge Hit Rate": metrics["edge_hits"] / metrics["requests"],
        "Cooperative Hit Rate": metrics["cooperative_hits"] / metrics["requests"],
        "Cloud Fetch Rate": metrics["cloud_fetches"] / metrics["requests"],
        "Deadline Satisfaction": metrics["deadline_satisfied"] / metrics["requests"],
        "Avg Latency ms": statistics.mean(metrics["latencies"]),
        "P95 Latency ms": p95,
        "P99 Latency ms": p99,
        "Avg Energy": statistics.mean(metrics["energy_costs"]),
        "Cache Evictions": metrics["cache_evictions"],
        "Load Imbalance": load_imbalance,
    }


def save_plots(results: pd.DataFrame):
    os.makedirs("plots", exist_ok=True)
    plot_specs = [
        ("Hit Rate", "hit_rate.png"),
        ("Deadline Satisfaction", "deadline_satisfaction.png"),
        ("Avg Latency ms", "avg_latency_ms.png"),
        ("Cloud Fetch Rate", "cloud_fetch_rate.png"),
    ]
    for metric, filename in plot_specs:
        plt.figure()
        plt.bar(results["Policy"], results[metric])
        plt.title(metric)
        plt.xticks(rotation=20)
        plt.tight_layout()
        plt.savefig(os.path.join("plots", filename), dpi=160)
        plt.close()


def main():
    os.makedirs("results", exist_ok=True)
    policies = ["LRU", "LFU", "DCCC_HASH", "DEADLINE_DCCC"]
    results = pd.DataFrame([run_simulation(policy) for policy in policies])
    results.to_csv("results/metrics.csv", index=False)
    save_plots(results)
    print("\nSimulation completed.\n")
    print(results.to_string(index=False))
    print("\nSaved: results/metrics.csv and plots/*.png")


if __name__ == "__main__":
    main()
