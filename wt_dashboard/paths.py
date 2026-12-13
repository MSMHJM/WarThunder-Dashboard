"""Default project paths, independent of the working directory."""

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
DATA_DIR = PROJECT_DIR / 'data'
TOOLS_DIR = PROJECT_DIR / 'tools'
TERRAIN_DIR = DATA_DIR / 'terrain_models'
TERRAIN_INDEX = TERRAIN_DIR / 'index.json'
REFERENCE_DIR = DATA_DIR / 'map_references'
