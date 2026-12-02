# -*- coding: utf-8 -*-
"""项目路径常量。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = ROOT / "config" / "settings.yaml"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "outputs"
KB_DIR = DATA_DIR / "kb"
REPORT_DIR = OUTPUT_DIR / "reports"
CHART_DIR = OUTPUT_DIR / "charts"
