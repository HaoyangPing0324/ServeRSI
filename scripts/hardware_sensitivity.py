"""Turn paired, already completed Uni3Sim v9 runs into shared probe scenarios."""
import hashlib
import json
import math
import tempfile
import shutil
from pathlib import Path

from predict_serving import METRICS, predicted_value, positive


def verified_bytes(entry):
    content = Path(entry["path"]).read_bytes()
    if hashlib.sha256(content).hexdigest() != entry["sha256"]:
        raise ValueError("artifact differs from recorded SHA-256")
    return content


def load_profile(data):
    try:
        return json.loads(data)
    except ValueError:
        import yaml  # Native Uni3Sim profiles are YAML; JSON fixtures need no dependencies.
        return yaml.safe_load(data)


def prepare(spec, directory):
    """Materialize manifests only. Never invoke the simulator."""
    root = (directory/spec["repo"]).resolve()
    manifest = json.loads((directory/spec["manifest"]).read_bytes())
    dest = (directory/spec["output_dir"]).resolve()
    field = spec["field"]
    if (manifest.get("version") != 9 or not manifest.get("cells") or not isinstance(field,list)
            or not field or not all(isinstance(k,str) and k for k in field)):
        raise ValueError("expected a v9 manifest and an existing numeric profile key path")
    low, high = positive(spec["low"]), positive(spec["high"])
    if low >= high or dest.exists():
        raise ValueError("require low < high and a fresh output directory")
    profiles = {(root/c["simulation"]["hardware-config"]).resolve() for c in manifest["cells"]}
    if len(profiles) != 1:
        raise ValueError("expected one base hardware profile per pool")
    base = profiles.pop()
    data = base.read_bytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=dest.parent))
    try:
        for label,value in (("low",low),("high",high)):
            profile = load_profile(data)
            if profile.get("hardware_id") != spec["hardware"]:
                raise ValueError("source profile hardware differs")
            node = profile
            for key in field[:-1]:
                node = node[key]
            positive(node[field[-1]])
            node[field[-1]] = value
            name = f"{label}.yaml"
            (stage/name).write_text(json.dumps(profile, allow_nan=False))
            for cell in manifest["cells"]:
                cell["simulation"]["hardware-config"] = str(dest/name)
            (stage/f"{label}.json").write_text(json.dumps(manifest, indent=2))
        stage.rename(dest)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return {"manifest_low":str(dest/"low.json"),"manifest_high":str(dest/"high.json"),
            "source_profile_sha256":hashlib.sha256(data).hexdigest(),"field":field}


def observe_cell(path, field, hardware, candidate, metric, limits):
    blob = path.read_bytes()
    record = json.loads(blob)
    plan = record["plan"]
    if (record["status"] != "success" or plan["cell_id"] != candidate
            or plan["execution_type"] != "cpu_simulation"
            or plan["requested"].get("backend") == "conformance"):
        raise ValueError("expected a successful hardware simulation for the candidate")
    if record["explicit_inputs_at_start"] != record["explicit_inputs_at_end"]:
        raise ValueError("simulation inputs changed")
    inputs = dict(record["explicit_inputs_at_start"])
    config, = inputs.pop("hardware-config")
    if config["status"] != "file":
        raise ValueError("missing runtime hardware profile fingerprint")
    hardware_entry = config["provenance"]
    profile = load_profile(verified_bytes(hardware_entry))
    if profile.get("hardware_id") != hardware:
        raise ValueError("profile hardware differs")
    node = profile
    for key in field[:-1]:
        node = node[key]
    x = positive(node.pop(field[-1]))
    options = dict(plan["requested"])
    del options["hardware-config"]
    artifact = record["artifacts"]["result"]
    result = json.loads(verified_bytes(artifact))
    provenance = result["execution_provenance"]
    if (result["main_chain_status"]["status"] != "executed"
            or provenance["performance_timing_status"] != "projected_by_midlayer"
            or set(provenance["loaded_hardware_ids"]) != {hardware}):
        raise ValueError("result has incompatible hardware or timing provenance")
    metrics = result["metrics"]
    feasible = all(predicted_value(metrics,k) <= bound for k,bound in limits.items())
    environment = {k:record.get(k) for k in ("simulation_python_environment",
        "native_runtime_at_start","sdk_python_environment_at_start","launch_data_at_end")}
    fixed = (profile,options,inputs,record["code_identity"],environment)
    trace = {"command_sha256": hashlib.sha256(blob).hexdigest(),
             "profile_sha256": hardware_entry["sha256"], "result_sha256": artifact["sha256"]}
    return x, predicted_value(metrics,metric), feasible, fixed, trace


def sensitivity(spec, directory):
    field = spec["field"]
    if not isinstance(field,list) or not field or not all(isinstance(k,str) and k for k in field):
        raise ValueError("field must be a nonempty hardware config key path")
    probability = positive(spec["p_high"])
    if probability >= 1:
        raise ValueError("p_high must lie strictly between zero and one")
    shared = None
    tasks, evidence = {}, {}
    for task_id, task in spec["tasks"].items():
        metric = task["metric"]
        higher = METRICS[metric] == "higher"
        scale = positive(task["reference"])
        limits = task.get("max_mean_latency_ms", {})
        if limits.keys() - {"mean_ttft_ms","mean_tpot_ms"}:
            raise ValueError("unsupported simulated latency constraint")
        for limit in limits.values():
            positive(limit)
        low, high, details = {}, {}, {}
        for candidate, files in task["candidates"].items():
            pair = [observe_cell(directory/files[k], field, spec["hardware"], candidate, metric, limits)
                    for k in ("low","high")]
            (x,y,ok,fixed,trace),(x2,y2,ok2,fixed2,trace2) = pair
            if x >= x2 or fixed != fixed2:
                raise ValueError("paired runs must change only the named parameter, from low to high")
            signal = (x,x2,trace["profile_sha256"],trace2["profile_sha256"])
            if shared is not None and shared != signal:
                raise ValueError("tasks do not share one hardware profile perturbation")
            shared = signal
            low[candidate] = (y/scale if higher else scale/y) if ok else 0
            high[candidate] = (y2/scale if higher else scale/y2) if ok2 else 0
            details[candidate] = {"low":trace, "high":trace2, "metric_low":y,"metric_high":y2,
                                  "log_elasticity": (math.log(y2)-math.log(y))/(math.log(x2)-math.log(x))}
        if not low:
            raise ValueError("empty candidate pool")
        tasks[task_id] = {"weight":positive(task.get("weight",1)), "scenarios":[
            {"p":1-probability,"signal":"low","utility":low},
            {"p":probability,"signal":"high","utility":high}]}
        evidence[task_id] = details
    if shared is None:
        raise ValueError("empty task set")
    return {"tasks":tasks, "evidence":evidence, "field":field, "hardware":spec["hardware"],
            "parameter_values":shared[:2], "p_high":probability}
