"""Build the three views in memory before reserving fresh output directories."""

from collections import Counter
from pathlib import Path
import re

from .config import digest, encode, validate
from .faults import arrivals, inject
from .rendering import render
from .scenarios import construct, truth


def build(config: dict) -> dict[str, bytes]:
    validate(config)
    trips = construct(config)
    labels = truth(trips)
    messages = render(config, trips)
    instances, ledger = inject(config, trips, messages)
    if len(instances) != config["count"]:
        raise ValueError("identity collision")
    files = {}
    manifest = []
    labels["instances"] = {}
    for position, key in enumerate(arrivals(config, instances), 1):
        item = instances[key]
        path = f"messages/{key}.json"
        files[f"generated/{path}"] = item.raw
        manifest.append(dict(instance=key, path=path, arrival=position,
                             route=f"/api/v1/submissions/{item.kind.lower()}"))
        labels["instances"][key] = dict(
            canonical=item.canonical, message_id=messages[item.canonical]["message_id"],
            observable=item.observable, replay_of=item.replay_of,
        )
    files["generated/arrival.json"] = encode(manifest)
    files["ground_truth/labels.json"] = encode(labels)
    files["private/manifest.json"] = encode(dict(
        config=config, config_sha256=digest(encode(config)), fault_ledger=ledger,
        counts=dict(Counter(i.kind for i in instances.values()), total=len(instances), clean=len(messages)),
        sha256={path: digest(raw) for path, raw in files.items()},
    ))
    return files


def export(config: dict, root: Path, dataset_id: str) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", dataset_id):
        raise ValueError("unsafe dataset ID")
    files = build(config)
    destinations = {}
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected an existing real data directory")
    for area in ("private", "ground_truth", "generated"):
        parent = root / area
        target = parent / dataset_id
        if parent.is_symlink() or target.is_symlink() or target.exists():
            raise FileExistsError(target)
        destinations[area] = target
    for target in destinations.values():
        target.mkdir(parents=True, mode=0o700)
    for name, raw in files.items():
        area, relative = name.split("/", 1)
        path = destinations[area] / relative
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as output:
            output.write(raw)
