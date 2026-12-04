from core.heat import TIER_HOT_BOUNDARY, VRAM_ADMISSION_THRESHOLD, tier, vram_eligible
from core.tiered_memory import Tier, heat_to_tier


def test_hot_and_vram_admission_agree_at_boundary():
    assert TIER_HOT_BOUNDARY == VRAM_ADMISSION_THRESHOLD == 0.70
    assert tier(0.70) == "hot"
    assert vram_eligible(0.70)
    assert heat_to_tier(0.70) is Tier.VRAM
    assert tier(0.6999) != "hot"
    assert not vram_eligible(0.6999)
    assert heat_to_tier(0.6999) is Tier.DDR5
