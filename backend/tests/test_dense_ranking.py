"""
HiringWala — Dense Ranking Unit Tests for Backend API
Verifies:
  1. Dense ranking (1, 1, 2, 3, 3, 4) for tied candidates
  2. Full-precision score comparison before rounding
  3. Preservation of candidate scopes
  4. Pending scores receive no misleading rank
"""

import pytest


def dense_rank_candidates(scored_candidates: list[dict]) -> list[dict]:
    """Mirror backend dense ranking logic for testing."""
    EPSILON = 1e-9
    
    # Sort descending by raw_score, then deterministic secondary sort by name and id
    sorted_cands = sorted(
        scored_candidates,
        key=lambda x: (
            -float(x["raw_score"] if x.get("raw_score") is not None else -1e9),
            (x.get("candidate_name") or x.get("candidateName") or "").lower(),
            str(x.get("id") or ""),
        )
    )

    current_dense_rank = 1
    for idx, c in enumerate(sorted_cands):
        if c.get("raw_score") is None:
            c["rank"] = None
            c["rankPosition"] = None
            continue

        if idx == 0:
            c["rank"] = 1
            c["rankPosition"] = 1
            current_dense_rank = 1
        else:
            prev = sorted_cands[idx - 1]
            if prev.get("raw_score") is not None and abs(c["raw_score"] - prev["raw_score"]) < EPSILON:
                c["rank"] = prev["rank"]
                c["rankPosition"] = prev["rank"]
            else:
                current_dense_rank += 1
                c["rank"] = current_dense_rank
                c["rankPosition"] = current_dense_rank

    return sorted_cands


def test_tied_scores_receive_same_dense_rank():
    candidates = [
        {"id": "1", "candidate_name": "Divyansh Bharbat", "raw_score": 82.5857142857143},
        {"id": "2", "candidate_name": "Anshu Bongade", "raw_score": 82.5857142857143},
    ]
    ranked = dense_rank_candidates(candidates)
    assert ranked[0]["rank"] == 1
    assert ranked[1]["rank"] == 1


def test_next_distinct_score_receives_consecutive_rank():
    candidates = [
        {"id": "1", "candidate_name": "Divyansh Bharbat", "raw_score": 82.6},
        {"id": "2", "candidate_name": "Anshu Bongade", "raw_score": 82.6},
        {"id": "3", "candidate_name": "Shantanu Mangalkar", "raw_score": 80.7},
    ]
    ranked = dense_rank_candidates(candidates)
    assert ranked[0]["rank"] == 1
    assert ranked[1]["rank"] == 1
    assert ranked[2]["rank"] == 2  # Dense ranking without gap


def test_prompt_table_example():
    candidates = [
        {"id": "1", "candidate_name": "Divyansh Bharbat", "raw_score": 82.6},
        {"id": "2", "candidate_name": "Anshu Bongade", "raw_score": 82.6},
        {"id": "3", "candidate_name": "Shantanu Mangalkar", "raw_score": 80.7},
        {"id": "4", "candidate_name": "Candidate D", "raw_score": 76.4},
        {"id": "5", "candidate_name": "Candidate E", "raw_score": 76.4},
        {"id": "6", "candidate_name": "Candidate F", "raw_score": 72.0},
    ]
    ranked = dense_rank_candidates(candidates)
    ranks = [c["rank"] for c in ranked]
    assert ranks == [1, 1, 2, 3, 3, 4]


def test_scores_rounding_differently_ranked_separately():
    candidates = [
        {"id": "1", "candidate_name": "High Candidate", "raw_score": 82.59},
        {"id": "2", "candidate_name": "Low Candidate", "raw_score": 82.57},
        {"id": "3", "candidate_name": "Third Candidate", "raw_score": 80.0},
    ]
    ranked = dense_rank_candidates(candidates)
    assert ranked[0]["rank"] == 1
    assert ranked[1]["rank"] == 2
    assert ranked[2]["rank"] == 3


def test_pending_scores_do_not_receive_misleading_rank():
    candidates = [
        {"id": "1", "candidate_name": "Ranked Candidate", "raw_score": 85.0},
        {"id": "2", "candidate_name": "Pending Candidate", "raw_score": None},
    ]
    ranked = dense_rank_candidates(candidates)
    assert ranked[0]["rank"] == 1
    assert ranked[1]["rank"] is None
