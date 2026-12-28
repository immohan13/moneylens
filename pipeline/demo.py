"""Demo copy of the app with sample data, served at /demo next to your own dashboard: python -m pipeline.demo

  (no flags)    build the demo site and refresh its data
  --data-only   refresh prices and news only (site already built)
  --reset       start again from the *.example.* samples, dropping changes made in the demo

Everything lives in .cache/demo: home/ holds the sample files under their normal names, so Manage and Import work in the
demo without touching your files; site/ is a second build of the web app with /demo as its base path.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import ROOT

BASE_PATH = "/demo"
DEMO = ROOT / ".cache" / "demo"
HOME, SITE, DATA = DEMO / "home", DEMO / "site", DEMO / "data"
SAMPLES = ("holdings", "watchlist", "transactions", "personal", "taste")


def seed(home: Path = HOME, reset: bool = False) -> None:
    if reset and home.exists():
        shutil.rmtree(home)
    if home.exists():
        return
    home.mkdir(parents=True)
    for name in SAMPLES:
        for sample in ROOT.glob(f"{name}.example.*"):
            shutil.copyfile(sample, home / f"{name}{sample.suffix}")


def env() -> dict[str, str]:
    """Environment that points the pipeline at the demo's folders instead of yours."""
    return {**os.environ, "MONEYLENS_HOME": str(HOME), "MONEYLENS_OUT": str(DATA)}


def build_site() -> None:
    web = ROOT / "web"
    built = web / "out-demo"
    shutil.rmtree(built, ignore_errors=True)
    subprocess.run(
        ["node", str(web / "node_modules" / "next" / "dist" / "bin" / "next"), "build"], cwd=web, check=True,
        env={**os.environ, "BASE_PATH": BASE_PATH, "DIST_DIR": "out-demo", "NEXT_PUBLIC_DEMO": "1", "NEXT_TELEMETRY_DISABLED": "1"},
    )
    # Next.js copies web/public, which includes your own generated data; it must never reach the demo.
    shutil.rmtree(built / "data", ignore_errors=True)
    shutil.rmtree(SITE, ignore_errors=True)
    shutil.move(str(built), SITE)


def publish() -> None:
    shutil.rmtree(SITE / "data", ignore_errors=True)
    shutil.copytree(DATA, SITE / "data")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-only", action="store_true")
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args(argv)
    fresh = args.reset or not (DATA / "portfolio.json").exists()
    seed(reset=args.reset)
    cmd = [sys.executable, "-m", "pipeline.build", "--no-ai", *([] if fresh else ["--no-docs"])]
    subprocess.run(cmd, cwd=ROOT, env=env(), check=True)
    if not args.data_only or not (SITE / "index.html").exists():
        build_site()
    publish()
    print(f"Demo ready: open {BASE_PATH} on the dashboard server.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
