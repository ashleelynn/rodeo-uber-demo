"""Export the trained LightGBM models and lookup tables to small JSON files,
so the deployed API can run without lightgbm, pandas or pyarrow.

    python3 scripts/export_for_vercel.py
"""
import json

import lightgbm as lgb
import pandas as pd


def compact(node):
    """Leaf -> float. Split -> [feature, kind, threshold_or_set, left, right]."""
    if "split_index" not in node:
        return node["leaf_value"]
    if node["decision_type"] == "==":
        cats = sorted(int(c) for c in str(node["threshold"]).split("||"))
        split = [node["split_feature"], "c", cats]
    else:
        split = [node["split_feature"], "n", node["threshold"]]
    return split + [compact(node["left_child"]), compact(node["right_child"])]


models = {}
for q in (10, 50, 90):
    dump = lgb.Booster(model_file=f"data/model_q{q}.txt").dump_model()
    models[q] = [compact(t["tree_structure"]) for t in dump["tree_info"]]

table = pd.read_parquet("data/training_table.parquet")
baseline = table.groupby(["PULocationID", "provider"])["baseline_fare_per_mile"].first()
pair_miles = table.groupby(["PULocationID", "DOLocationID"])["trip_miles"].median()

out = {
    "features": dump["feature_names"],
    "models": models,
    "baseline": {f"{pu}|{prov}": float(v) for (pu, prov), v in baseline.items()},
    "global_baseline": float(table["baseline_fare_per_mile"].median()),
    "pair_miles": {f"{pu}|{do}": float(v) for (pu, do), v in pair_miles.items()},
    "global_miles": float(table["trip_miles"].median()),
}
with open("data/model_bundle.json", "w") as f:
    json.dump(out, f, separators=(",", ":"))
print("wrote data/model_bundle.json")
