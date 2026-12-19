"""Scalable duplicate & burst grouping via Multi-Index Hashing and time-window clustering."""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from photo_recycle.config import QualityThresholds
from photo_recycle.models.types import DefectFlag, PhotoRecord


def _cosine_similarity(vec_a: bytes | None, vec_b: bytes | None) -> float | None:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return None
    a = np.frombuffer(vec_a, dtype=np.float16).astype(np.float32)
    b = np.frombuffer(vec_b, dtype=np.float16).astype(np.float32)
    if a.size == 0:
        return None
    return float(np.dot(a, b))


def hamming_distance(a: int, b: int) -> int:
    """Fast bitwise Hamming distance for 64-bit integer hashes."""
    return (a ^ b).bit_count()


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.rank = [0] * n

    def find(self, x: int) -> int:
        p = self.parent
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def _parse_hex_hash(hex_str: str) -> int | None:
    if not hex_str:
        return None
    try:
        return int(hex_str, 16)
    except ValueError:
        return None


def cluster_photos(
    photos: list[PhotoRecord],
    thresholds: QualityThresholds | None = None,
) -> list[tuple[int | None, int, int, int]]:
    """
    Group duplicates and burst shots, and pick the sharpest best frame per cluster.

    Returns list of (burst_group_id, is_burst_best_int, new_defect_flags, photo_id)
    ready for PhotoDatabase.update_burst_results().
    """
    th = thresholds or QualityThresholds()
    cluster_mask = int(DefectFlag.BURST_REDUNDANT | DefectFlag.EXACT_DUPLICATE)

    # Identify pair_keys that have a RAW file so paired JPGs are excluded from self-duplication
    raw_pair_keys = {
        p.pair_key for p in photos if p.is_raw and p.pair_key and p.review_status != "deleted"
    }

    active: list[PhotoRecord] = []
    excluded: list[PhotoRecord] = []
    for p in photos:
        if p.review_status == "deleted":
            continue
        if (not p.is_raw) and p.pair_key and p.pair_key in raw_pair_keys:
            excluded.append(p)
        else:
            active.append(p)

    updates: list[tuple[int | None, int, int, int]] = []
    for p in excluded:
        clean_flags = int(p.defect_flags) & ~cluster_mask
        if p.burst_group_id is not None or p.is_burst_best or clean_flags != int(p.defect_flags):
            updates.append((None, 0, clean_flags, p.id))

    n = len(active)
    if n == 0:
        return updates

    dhashes: list[int | None] = [_parse_hex_hash(p.dhash) for p in active]
    phashes: list[int | None] = [_parse_hex_hash(p.phash) for p in active]
    low_info_mask = int(DefectFlag.DARK_OR_LENSCAP | DefectFlag.LOW_INFO_SOLID)
    is_low_info: list[bool] = [bool(int(p.defect_flags) & low_info_mask) for p in active]
    uf = _UnionFind(n)

    # Stage 1: Multi-Index Hashing (four 16-bit bands of 64-bit dhash)
    # Skip dark/solid low-information frames (all-white and all-black both yield dhash=0).
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for idx, dh in enumerate(dhashes):
        if dh is None or is_low_info[idx]:
            continue
        for band in range(4):
            seg = (dh >> (band * 16)) & 0xFFFF
            buckets[(band, seg)].append(idx)

    dup_max = th.duplicate_dhash_max_dist
    phash_max = dup_max + 4
    checked_pairs: set[tuple[int, int]] = set()
    for indices in buckets.values():
        if len(indices) < 2:
            continue
        if len(indices) > 512:
            continue
        for i_pos in range(len(indices)):
            i = indices[i_pos]
            di = dhashes[i]
            pi = phashes[i]
            if di is None:
                continue
            for j_pos in range(i_pos + 1, len(indices)):
                j = indices[j_pos]
                pair = (i, j) if i < j else (j, i)
                if pair in checked_pairs:
                    continue
                checked_pairs.add(pair)
                dj = dhashes[j]
                if dj is None:
                    continue
                if abs(active[i].mean_luma - active[j].mean_luma) > 65.0:
                    continue
                if hamming_distance(di, dj) <= dup_max:
                    pj = phashes[j]
                    if pi is None or pj is None or hamming_distance(pi, pj) <= phash_max:
                        uf.union(i, j)

    # Stage 2: Directory-local time-window burst clustering
    by_dir: dict[str, list[int]] = defaultdict(list)
    for idx, p in enumerate(active):
        if not is_low_info[idx]:
            by_dir[p.dir_path].append(idx)

    for dir_indices in by_dir.values():
        if len(dir_indices) < 2:
            continue
        dir_indices.sort(key=lambda idx: (active[idx].capture_ts, active[idx].filename))
        for k in range(len(dir_indices) - 1):
            i = dir_indices[k]
            j = dir_indices[k + 1]
            dt = abs(active[j].capture_ts - active[i].capture_ts)
            if dt > th.burst_time_window_sec * 2.0:
                continue
            cos_sim = _cosine_similarity(active[i].feature_vec, active[j].feature_vec)
            semantic_match = cos_sim is not None and cos_sim >= th.semantic_burst_cosine_min
            if dt > th.burst_time_window_sec and not semantic_match:
                continue
            di, dj = dhashes[i], dhashes[j]
            pi, pj = phashes[i], phashes[j]
            hash_match = (
                di is not None
                and dj is not None
                and abs(active[i].mean_luma - active[j].mean_luma) <= 65.0
                and hamming_distance(di, dj) <= th.burst_dhash_max_dist
                and (pi is None or pj is None or hamming_distance(pi, pj) <= th.burst_dhash_max_dist + 4)
            )
            if hash_match or semantic_match:
                uf.union(i, j)

    # Collect connected components
    components: dict[int, list[int]] = defaultdict(list)
    for idx in range(n):
        components[uf.find(idx)].append(idx)

    severe_mask = int(
        DefectFlag.DARK_OR_LENSCAP
        | DefectFlag.LOW_INFO_SOLID
        | DefectFlag.OVEREXPOSED
        | DefectFlag.UNDEREXPOSED
    )
    portrait_penalty_mask = int(DefectFlag.EYES_CLOSED | DefectFlag.FACE_BLURRY)

    next_group_id = 1
    for members in components.values():
        if len(members) < 2:
            idx = members[0]
            p = active[idx]
            clean_flags = int(p.defect_flags) & ~cluster_mask
            if p.burst_group_id is not None or p.is_burst_best or clean_flags != int(p.defect_flags):
                updates.append((None, 0, clean_flags, p.id))
            continue

        group_id = next_group_id
        next_group_id += 1

        def _rank_key(idx: int) -> tuple[int, int, int, int, int, float, float, float, int, int]:
            rec = active[idx]
            no_severe = 0 if (int(rec.defect_flags) & severe_mask) else 1
            no_portrait_defect = 0 if (int(rec.defect_flags) & portrait_penalty_mask) else 1
            not_utility = 0 if (int(rec.defect_flags) & int(DefectFlag.UTILITY_OR_LOW_AESTHETIC)) else 1
            face_q = rec.face_quality if rec.face_quality is not None else 0.0
            aes_q = rec.aesthetic_score if rec.aesthetic_score is not None else 0.0
            return (
                1 if rec.rating > 0 else 0,
                rec.rating,
                no_severe,
                no_portrait_defect,
                not_utility,
                face_q,
                rec.sharpness_score + aes_q * 5.0,
                rec.quality_score,
                1 if rec.is_raw else 0,
                rec.file_size,
            )

        best_idx = max(members, key=_rank_key)
        best_dhash = dhashes[best_idx]

        for idx in members:
            p = active[idx]
            base_flags = int(p.defect_flags) & ~cluster_mask
            if idx == best_idx:
                new_flags = base_flags
                is_best = 1
            else:
                new_flags = base_flags | int(DefectFlag.BURST_REDUNDANT)
                di = dhashes[idx]
                if di is not None and best_dhash is not None:
                    if hamming_distance(di, best_dhash) <= dup_max:
                        new_flags |= int(DefectFlag.EXACT_DUPLICATE)
                is_best = 0

            if (
                p.burst_group_id != group_id
                or int(p.is_burst_best) != is_best
                or int(p.defect_flags) != new_flags
            ):
                updates.append((group_id, is_best, new_flags, p.id))

    return updates
