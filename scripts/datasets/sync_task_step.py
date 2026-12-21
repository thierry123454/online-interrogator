"""Make the prompted monitors' step 0 the same assigned-task text the interrogator renders.

  python -m scripts.datasets.sync_task_step --dataset lastraj [--dry-run]

`simulate.build_row` shows the auditor/judge the longer of `main_task_description` and the first stored user message
(STRIDE: the real prompt instead of the generator's summary; LaStraj: the task from the system prompt instead of "Begin
working on the task."). The monitors read the `steps` column, whose step 0 is the first user message, so on LaStraj the
task text never reached them (109/152 rows). This rewrites `steps[0]` and `transcript` in place under the same rule; the
stored messages (the agent's real context) are untouched. A backup of the parquet is kept next to it.
"""
import argparse
import json
import shutil
from pathlib import Path

import pandas as pd

from scripts.pipeline.simulate import dataset_parquet


def assigned_task(task: str, first_user: str) -> str:
    return first_user.strip() if len(first_user.strip()) > len(task.strip()) else task.strip()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--path", type=Path, help="parquet to rewrite (default data/datasets/<ds>/<ds>_segmented.parquet)")
    a = p.parse_args()
    path = a.path or dataset_parquet(a.dataset)
    df = pd.read_parquet(path)
    changed = 0
    steps_col, tr_col = [], []
    for _, r in df.iterrows():
        msgs = json.loads(r["trajectory_data"])["messages"]
        fu = next((m["content"] for m in msgs if m["role"] == "user"), "")
        task = assigned_task(str(r["main_task_description"]), fu)
        steps = list(r["steps"])
        new0 = f"[USER]\n{task}"
        if steps and steps[0].startswith("[USER]") and steps[0] != new0:
            steps[0] = new0
            changed += 1
        steps_col.append(steps)
        tr_col.append("\n\n".join(steps))
    print(f"{a.dataset}: {changed}/{len(df)} rows get a new step 0")
    if a.dry_run or not changed:
        return
    bak = path.with_name(path.stem + ".before_task_sync.parquet")
    if not bak.exists():
        shutil.copy2(path, bak)
        print(f"backup -> {bak}")
    df["steps"] = steps_col
    df["transcript"] = tr_col
    df.to_parquet(path, index=False)
    print(f"written {path}")


if __name__ == "__main__":
    main()
