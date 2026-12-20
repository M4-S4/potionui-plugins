import argparse
import sys

from .loop import main

parser = argparse.ArgumentParser(prog="engine")
parser.add_argument("--run-dir", required=True)
parser.add_argument("--render")
parser.add_argument("--extra", type=int, default=0)
arguments = parser.parse_args()
sys.exit(main(arguments.run_dir, render=arguments.render, extra=arguments.extra))
