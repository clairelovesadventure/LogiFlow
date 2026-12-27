import argparse
from pathlib import Path

from .config import load
from .export import export


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate an isolated synthetic logistics dataset")
    parser.add_argument("config", type=Path)
    parser.add_argument("dataset_id")
    args = parser.parse_args()
    try:
        config = load(args.config)
        export(config, Path(__file__).resolve().parents[2] / "data", args.dataset_id)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"{args.dataset_id}: {config['count']} instances")


if __name__ == "__main__":
    main()
