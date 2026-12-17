import argparse
import sys

from engine.loop import main

parser = argparse.ArgumentParser(prog="engine")
parser.add_argument("--run-dir", required=True)
sys.exit(main(parser.parse_args().run_dir))
