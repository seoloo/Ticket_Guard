"""Compatibility entry point for the raw consumer outage integration check."""
import sys

from tests.integration.outage import run


if __name__ == '__main__':
    run(sys.argv[1])
