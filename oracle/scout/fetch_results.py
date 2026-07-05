"""
fetch_results.py — download the international-results dataset (strength-model input)
===================================================================================
Source: martj42/international_results (public, redistributable). Feeds the L2 model;
used by the kickoff board and the crucible backtests.

Usage: python oracle/scout/fetch_results.py
"""

import os, urllib.request

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RESULTS_CSV = os.path.join(_ROOT, "data", "results.csv")
RESULTS_URL = "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"


def update_results(verbose=True):
    """Download the latest results.csv; returns its path. Failures are non-fatal
    (falls back to the local cache)."""
    if verbose:
        print("[data] updating international results (results.csv) ...")
    try:
        os.makedirs(os.path.dirname(RESULTS_CSV), exist_ok=True)
        urllib.request.urlretrieve(RESULTS_URL, RESULTS_CSV)
        if verbose:
            from oracle.model.goal_miner import load_matches
            print(f"       done: {len(load_matches(RESULTS_CSV))} matches")
    except Exception as e:
        if verbose:
            print(f"       failed ({e}), continuing with local cache")
    return RESULTS_CSV


if __name__ == "__main__":
    update_results()
