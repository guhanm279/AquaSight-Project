"""python tools/seed_demo_data.py [--clear]   — load (or remove) the demo scenario."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.demo_utils import clear_demo_data, load_demo_scenario  # noqa: E402

if __name__ == "__main__":
    if "--clear" in sys.argv:
        clear_demo_data()
        print("Demo data removed.")
    else:
        print(f"Created {load_demo_scenario()} demo reports.")
