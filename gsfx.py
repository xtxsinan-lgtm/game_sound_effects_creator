#!/usr/bin/env python3
"""Thin CLI launcher for `game_sound_effects_creator` (`gsfx`)."""
import sys
from game_sound_effects_creator.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
