"""Bayesian linear residual model and frozen, equal-pool acquisition policies."""
import json
import math
import random
from itertools import combinations
from statistics import NormalDist

POLICIES = ("raw", "median", "random", "posterior_mean", "thompson")
# Independent zero-mean Normal priors on log-scale additive effects.
PRIOR_SD = (0.12, 0.20, 0.15, 0.15, 0.12, 0.20)
NOISE_SD = 0.15


def features(scope, mechanism):
    hardware, framework, topology, conditions, _, _ = json.loads(scope)
    return (("global",), ("mechanism", mechanism), ("backend", hardware, framework),
            ("backend-mechanism", hardware, framework, mechanism),
            ("workload", topology, json.dumps(conditions["workload"], sort_keys=True), mechanism),
            ("local", scope, mechanism))


def comparable_metric(left, right):
    if left[-2:] != right[-2:]:
        return False
    return left[-2] != "objective_index" or left[3]["objective_definition"] == right[3]["objective_definition"]


def transfer_weights(db, scope):
    """Regularized least squares on pre-observation forecasts versus the raw forecast."""
    target = json.loads(scope)
    stats = {}
    for past_scope, mechanism, residual, key, blob in db.execute("""
            SELECT o.scope,o.mechanism,o.residual,o.candidate,s.forecast
            FROM observations o JOIN studies s USING(study) ORDER BY study,candidate"""):
        past = json.loads(past_scope)
        if past[:2] != target[:2] or not comparable_metric(past, target):
            continue
        row = json.loads(blob)["candidates"][key]
        # Use the original correction even when the executed model shrank it.
        delta = row.get("unshrunk_log_mean", row.get("log_residual_mean"))
        if delta is None or abs(delta) < 1e-12:
            continue
        count, xy, xx = stats.get(mechanism, (0, 0., 0.))
        # Bound the leverage of a single extreme forecast/observation.
        scale = max(1., abs(delta), abs(residual))
        x, y = delta / scale, residual / scale
        stats[mechanism] = count + 1, xy + x*y, xx + x*x
    prior = 4 * NOISE_SD**2
    return {k: (max(0., min(1., (prior+xy)/(prior+xx))), n)
            for k,(n,xy,xx) in stats.items()}


def reserve_pair(rows, ranking, joint, direction):
    """Choose two unmeasured alternatives by expected best attainable metric."""
    if len(ranking) < 3:
        return ranking[1:3]
    normal = NormalDist()
    pairs = combinations(ranking[1:], 2)
    def value(pair):
        a,b = pair
        ma,mb = (rows[k]["posterior_mean"] for k in pair)
        variance = max(0., joint[a][a] + joint[b][b] - 2*joint[a][b])
        if variance < 1e-14:
            best = max(ma,mb) if direction == "higher" else min(ma,mb)
        else:
            sd = math.sqrt(variance)
            ratio = math.log(ma/mb)/sd
            if direction == "higher":
                best = ma*normal.cdf(ratio+sd/2) + mb*normal.cdf(-ratio+sd/2)
            else:
                best = ma*normal.cdf(-ratio-sd/2) + mb*normal.cdf(ratio-sd/2)
        return (sum(rows[k]["eligible"] for k in pair), best if direction == "higher" else -best)
    return list(max(pairs, key=value))


def posterior(db, scope, candidates, seed):
    """Condition the joint Gaussian of candidate effects on historical observations.

    Sequential Gaussian conditioning also propagates a joint posterior draw by
    conditioning a prior draw with simulated observation noise (Matheron's rule).
    """
    target = json.loads(scope)
    history = []
    for study, candidate, past_scope, mechanism, residual, repeats, mad in db.execute("""
            SELECT study,candidate,scope,mechanism,residual,repeats,log_mad
            FROM observations LEFT JOIN observation_noise USING(study,candidate)
            ORDER BY study,candidate"""):
        if comparable_metric(json.loads(past_scope), target):
            # Repeats share one deployment: do not treat them as independent labels.
            sd = max(NOISE_SD, 1.4826 * mad) if repeats and repeats >= 3 else NOISE_SD
            history.append((features(past_scope, mechanism), residual, study, candidate, sd))

    current = {key: features(scope, row["mechanism"]) for key, row in sorted(candidates.items())}
    variance = {}
    for group in [*current.values(), *(item[0] for item in history)]:
        variance.update(zip(group, (v*v for v in PRIOR_SD)))
    keys = sorted(variance)
    index = {key: i for i, key in enumerate(keys)}
    n = len(keys)
    cov = [[0.0] * n for _ in keys]
    mean = [0.0] * n
    rng = random.Random(seed)
    draw = [rng.gauss(0, math.sqrt(variance[k])) for k in keys]
    for i, k in enumerate(keys):
        cov[i][i] = variance[k]
    for group, residual, _, _, sd in history:
        active = [index[k] for k in group]
        cross = [sum(row[j] for j in active) for row in cov]
        total = sd**2 + sum(cross[j] for j in active)
        error = residual - sum(mean[j] for j in active)
        sample_error = residual - sum(draw[j] for j in active) - rng.gauss(0, sd)
        for i in range(n):
            gain = cross[i] / total
            mean[i] += gain * error
            draw[i] += gain * sample_error
            for j in range(n):
                cov[i][j] -= gain * cross[j]
    weights = transfer_weights(db, scope)
    for key, group in current.items():
        active = [index[k] for k in group]
        mu = sum(mean[i] for i in active)
        var = max(0.0, sum(cov[i][j] for i in active for j in active))
        raw = candidates[key]["raw"]
        weight, count = weights.get(candidates[key]["mechanism"], (1., 0))
        # Shrink the location only: weak calibration evidence does not establish certainty.
        shift = (weight-1)*mu
        candidates[key].update(unshrunk_log_mean=mu, transfer_weight=weight, transfer_labels=count,
                               log_residual_mean=mu+shift, log_residual_sd=math.sqrt(var),
                               posterior_mean=raw * math.exp(mu + shift + var/2),
                               thompson=raw * math.exp(shift + sum(draw[i] for i in active)))
    active = {key: [index[k] for k in group] for key, group in current.items()}
    joint = {a: {b: sum(cov[i][j] for i in left for j in right)
                 for b, right in active.items()} for a, left in active.items()}
    return [[study, candidate] for _, _, study, candidate, _ in history], joint


def benchmark_signals(rows, joint, direction, reference):
    """Conditional expected utility given one bit from a future noisy benchmark.

    For joint-normal log effects X,Y, E[exp(X) | Y > E[Y]] equals
    E[exp(X)] * 2 * Phi(Cov(X,Y) / SD(Y)). The two outcomes have equal mass.
    """
    eligible = [key for key in sorted(rows) if rows[key]["eligible"]]
    if not eligible:
        return {}
    scale = reference or max(rows[k]["posterior_mean"] for k in eligible)
    result = {}
    for measured in sorted(rows):
        sd = math.sqrt(max(0.0, joint[measured][measured]) + NOISE_SD**2)
        high, low = {}, {}
        for key in eligible:
            shift = math.erf(joint[key][measured] / (sd * math.sqrt(2)))
            mean = rows[key]["posterior_mean"] / scale
            high[key], low[key] = mean * (1 + shift), mean * (1 - shift)
        if direction == "lower":
            # A shared constant preserves differences in expected latency.
            ceiling = max(max(high.values()), max(low.values()))
            high = {k: ceiling-v for k,v in high.items()}
            low = {k: ceiling-v for k,v in low.items()}
        result[measured] = {"scenarios": [
            {"p": 0.5, "signal": "above_median", "utility": high},
            {"p": 0.5, "signal": "below_median", "utility": low}]}
    return result


def positive(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        raise ValueError("expected a positive finite policy parameter")
    return value


def select(db, scope, rows, plan, study, direction):
    spec = plan["selection"]
    if not isinstance(spec, dict) or spec.keys() - {
            "policy", "seed", "incumbent", "card_hours", "max_mean_latency_ms", "audit_pool",
            "explore_rounds", "latency_margin", "max_measured_latency_ms"}:
        raise ValueError("unknown selection settings")
    policy = spec["policy"]
    seed = spec["seed"]
    if policy not in POLICIES or type(seed) is not int or type(spec.get("audit_pool", False)) is not bool:
        raise ValueError("invalid selection policy, seed or audit_pool")
    if any("raw" not in row for row in rows.values()):
        raise ValueError("missing forecasts for selection")
    costs = spec.get("card_hours", {})
    if "card_hours" in spec and (not isinstance(costs, dict) or set(costs) != set(rows) or "incumbent" not in spec):
        raise ValueError("cost-aware selection requires six costs and a measured incumbent")
    incumbent = positive(spec["incumbent"]) if "incumbent" in spec else None
    limits = spec.get("max_mean_latency_ms", {})
    if not isinstance(limits, dict) or limits.keys() - {"mean_ttft_ms", "mean_tpot_ms"}:
        raise ValueError("only mean latency constraints are supported")
    for limit in limits.values():
        positive(limit)
    history, joint = posterior(db, scope, rows, f"{seed}:{study}:posterior")
    rng = random.Random(f"{seed}:{study}:random")
    for key in sorted(rows):
        row = rows[key]
        row["eligible"] = all(row["guard_predictions"][m] <= v for m, v in limits.items())
        row["card_hours"] = positive(costs[key]) if costs else 1.0
        row["random"] = rng.random()
    tail = spec.get("max_measured_latency_ms", {})
    if not isinstance(tail, dict) or tail.keys() - {"p99_ttft_ms", "p99_tpot_ms", "p95_ttft_ms", "p95_tpot_ms", "mean_ttft_ms", "mean_tpot_ms"}:
        raise ValueError("unknown observed latency metric")
    for value in tail.values():
        positive(value)
    rounds = spec.get("explore_rounds", [])
    if not isinstance(rounds, list) or any(type(i) is not int or i < 1 for i in rounds):
        raise ValueError("explore_rounds needs positive round numbers")
    margin = spec.get("latency_margin", 0)
    if type(margin) not in (int, float) or not math.isfinite(margin) or margin < 0:
        raise ValueError("latency_margin must be finite and nonnegative")
    uncertain = {k for k,r in rows.items() if not r["eligible"] and
                 all(r["guard_predictions"][m] <= v*(1+margin) for m,v in limits.items())}
    explore = plan["iteration"] in rounds and bool(uncertain)
    if not explore and not any(row["eligible"] for row in rows.values()):
        raise ValueError("no candidate meets the frozen predicted latency limits")

    def order(key, method):
        row = rows[key]
        priority = key not in uncertain if explore else not row["eligible"]
        estimate = row["estimate" if method == "median" else method]
        if method == "random":
            score = estimate
        else:
            gain = estimate - (incumbent or 0)
            gain = gain if direction == "higher" else -gain
            score = max(0, gain) / row["card_hours"] if costs else gain
            return (priority, -score, -gain, key)
        return (priority, -score, key)

    rankings = {method: sorted(rows, key=lambda k: order(k, method)) for method in POLICIES}
    ranking = rankings[policy]
    carry = reserve_pair(rows, ranking, joint, direction) if policy in ("thompson","posterior_mean") else ranking[1:3]
    return ranking, {"settings": spec, "rankings": rankings, "carry": carry, "training_observations": history,
                              "benchmark_signals": benchmark_signals(rows, joint, direction, incumbent),
                              "exploring_latency": explore, "model_version": 3, "prior_sd": PRIOR_SD, "noise_sd": NOISE_SD}
