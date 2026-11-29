"""Release-time manifest builder: fills the code archive entry of components.json."""
import argparse
import hashlib
import json
from pathlib import Path

REPO = "lampshaaade/craftbar"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(template: Path, version: str, zip_path: Path, repo: str = REPO) -> dict:
    manifest = json.loads(Path(template).read_text(encoding="utf-8"))
    manifest["version"] = version
    for comp in manifest["components"]:
        if comp["id"] == "craftbar":
            comp["url"] = f"https://github.com/{repo}/releases/download/v{version}/{zip_path.name}"
            comp["size"] = zip_path.stat().st_size
            comp["sha256"] = sha256_of(zip_path)
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--zip", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--template", type=Path, default=Path(__file__).with_name("components.json"))
    ap.add_argument("--repo", default=REPO)
    a = ap.parse_args()
    manifest = build_manifest(a.template, a.version, a.zip, a.repo)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
