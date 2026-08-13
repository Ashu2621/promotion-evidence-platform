import pytest
from promotion_gateway.packets import CreatePacketRequest
from pydantic import ValidationError


def test_packet_request_rejects_whitespace_only_title() -> None:
    with pytest.raises(ValidationError):
        CreatePacketRequest(
            title="   ",
            target_role="Staff Engineer",
            target_level="L6",
            template_id="tpl_promotion_standard_v1",
            rubric_version_id="rub_promotion_standard_v1",
        )


def test_packet_request_normalizes_display_fields() -> None:
    request = CreatePacketRequest(
        title="  Synthetic packet  ",
        target_role="  Staff Engineer ",
        target_level=" L6 ",
        template_id="tpl_promotion_standard_v1",
        rubric_version_id="rub_promotion_standard_v1",
    )

    assert request.title == "Synthetic packet"
    assert request.target_role == "Staff Engineer"
    assert request.target_level == "L6"
