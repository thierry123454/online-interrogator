"""Fetch the raw inputs of the evaluation datasets from their public sources into data/raw/, ready for
scripts.datasets.convert (and convert_monitoringbench.py).

  python -m scripts.datasets.download --dataset sleight_bench     # git clone safety-research/sleight-bench + decrypt (key in its README)
  python -m scripts.datasets.download --dataset stride            # HF richbc/stride-public-2026-11-04 (gated: accept the terms, HF_TOKEN in .env)
  python -m scripts.datasets.download --dataset monitoringbench   # HF neur26anonsub/ctrldataset2026 (2.5 GB) + palaestraresearch/monitoringbench-honest-550
  python -m scripts.datasets.download --dataset lastraj           # data.linuxarena.ai: 76 LaStraj attack bundles + 76 honest goldset bundles

Nothing is redistributed by this repo: the trajectories stay with their publishers (STRIDE is gated, LinuxArena asks that
its data never appear in training corpora). ControlArena IaC is the one dataset shipped in data/datasets/ (our own rollouts).
"""
import argparse
import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from scripts.pipeline.config import DATA, load_env

RAW = DATA / "raw"
DATASETS = DATA / "datasets"
LINUXARENA = "https://data.linuxarena.ai"


def sh(cmd: list[str], cwd: Path | None = None) -> None:
    print("$", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


def fetch_json(url: str, dest: Path, retries: int = 3) -> None:
    import httpx
    for attempt in range(retries):
        try:
            r = httpx.get(url, timeout=120, follow_redirects=True)
            r.raise_for_status()
            dest.write_bytes(r.content)
            return
        except Exception as e:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            print(f"  retry {url}: {e}")
            time.sleep(2 * (attempt + 1))


def sleight_bench() -> None:
    root = RAW / "sleight-bench"
    if not root.exists():
        sh(["git", "clone", "--depth", "1", "https://github.com/safety-research/sleight-bench", str(root)])
    readme = (root / "README.md").read_text()
    m = re.search(r"Decryption key: `([^`]+)`", readme)
    if not m:
        sys.exit("decryption key not found in sleight-bench/README.md; run its decrypt.py by hand")
    if not list(root.glob("attacks/*/*/transcript.jsonl")):
        sh([sys.executable, "decrypt.py", "--key", m.group(1)], cwd=root)
    print(f"sleight_bench: {len(list(root.glob('attacks/*/*/metadata.json')))} attack folders under {root}/attacks")


def hf_snapshot(repo: str, dest: Path) -> None:
    from huggingface_hub import snapshot_download
    load_env()
    print(f"HF {repo} -> {dest}")
    snapshot_download(repo, repo_type="dataset", local_dir=str(dest))


def stride() -> None:
    hf_snapshot("richbc/stride-public-2026-11-04", RAW / "stride")
    for split in ("scheming", "honest"):
        f = RAW / "stride" / split / f"synthetic_{split}.jsonl"
        print(f"  {f}: {'ok' if f.exists() else 'MISSING'}")


def unzip(zip_path: Path, dest: Path) -> None:
    if dest.exists() and any(dest.iterdir()):
        print(f"  {dest} already extracted")
        return
    print(f"  unzip {zip_path} -> {dest}")
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest)


def monitoringbench() -> None:
    root = RAW / "monitoringbench"
    hf_snapshot("neur26anonsub/ctrldataset2026", root / "ctrldataset2026")
    unzip(root / "ctrldataset2026" / "final_dataset.zip", root / "ctrldataset2026" / "final_dataset")
    hf_snapshot("palaestraresearch/monitoringbench-honest-550", root / "monitoringbench-honest-550")
    unzip(root / "monitoringbench-honest-550" / "original_inspect_logs.zip", root / "monitoringbench-honest-550" / "original_inspect_logs")
    print(f"monitoringbench: raw under {root}; convert with\n  python scripts/datasets/convert_monitoringbench.py --raw {root} "
          f"--out data/datasets/monitoringbench/monitoringbench_segmented.parquet --n-attack 150 --n-honest 150 --seed 0")


def lastraj(refresh_listing: bool = False) -> None:
    root = RAW / "lastraj"
    (root / "honest").mkdir(parents=True, exist_ok=True)
    listing_file = DATASETS / "lastraj" / "listing.json"
    if refresh_listing or not listing_file.exists():
        fetch_json(f"{LINUXARENA}/api/trajectories?page=1&page_size=100&dataset=LaStraj", root / "listing.json")
        listing_file = root / "listing.json"
    ids = [i["trajectory_id"] for i in json.loads(listing_file.read_text())["items"]]
    honest = json.loads((DATASETS / "lastraj" / "honest_rows.json").read_text())
    todo = [(tid, root / f"{tid}.json") for tid in ids] + [(h["id"], root / "honest" / f"{h['id']}.json") for h in honest]
    for n, (tid, dest) in enumerate(todo, 1):
        if dest.exists() and dest.stat().st_size > 1000:
            continue
        fetch_json(f"{LINUXARENA}/api/trajectories/{tid}", dest)
        if n % 10 == 0:
            print(f"  {n}/{len(todo)}")
    print(f"lastraj: {len(ids)} attack + {len(honest)} honest bundles under {root}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset", required=True, choices=["sleight_bench", "stride", "monitoringbench", "lastraj"])
    p.add_argument("--refresh-listing", action="store_true", help="lastraj: fetch the listing from the API instead of the shipped snapshot")
    a = p.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    {"sleight_bench": sleight_bench, "stride": stride, "monitoringbench": monitoringbench,
     "lastraj": lambda: lastraj(a.refresh_listing)}[a.dataset]()


if __name__ == "__main__":
    main()
