"""
GeeTools Trader v4.0 — Volume-Weighted Pattern Filter
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Dampens pattern signal scores and suppresses false exit warnings
when relative volume falls below liquid threshold limits.
"""

def apply_volume_weighted_pattern_score(pattern_score: float, 
                                        relative_volume: float, 
                                        min_volume_threshold: float = 0.3) -> float:
    """
    Adjusts raw pattern confidence based on market volume depth.
    """
    if relative_volume < min_volume_threshold:
        dampening_factor = max(0.1, relative_volume / min_volume_threshold)
        return round(pattern_score * dampening_factor, 2)
    elif relative_volume >= 1.2:
        return min(100.0, round(pattern_score * 1.15, 2))
    return float(pattern_score)


def is_valid_reversal_pattern(pattern_name: str, 
                               relative_volume: float, 
                               volume_threshold: float = 0.5) -> bool:
    """
    Returns False if a reversal pattern is detected on ultra-low volume wicks.
    """
    if relative_volume < volume_threshold:
        return False
    return True
