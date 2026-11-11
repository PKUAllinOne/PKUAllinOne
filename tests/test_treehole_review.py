"""自动初筛使用同签名回放，不请求模型，不需要 key。"""

import pytest

from scripts.treehole_review import validate_review


def valid():
    return {"decision": "keep", "reasons": ["有具体经验"], "relevant": True,
            "useful": True, "privacy_risk": False, "time_context_ok": True}


def test_accept_and_reject_risk():
    assert validate_review(valid())["decision"] == "keep"
    assert validate_review({**valid(), "privacy_risk": True})["decision"] == "drop"
    assert validate_review({**valid(), "time_context_ok": False})["decision"] == "drop"


@pytest.mark.parametrize("response", [{}, {**valid(), "relevant": "true"},
                                      {**valid(), "reasons": []}])
def test_malformed_review_rejected(response):
    with pytest.raises(ValueError):
        validate_review(response)


