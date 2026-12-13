from __future__ import annotations

from typing import Any

from app.ai.schemas import GenerationRequest, StructuredContent
from app.referrals.service import ReferralService


async def create_amharic_version(
    generator: Any,
    content_repository: Any,
    source_post: dict[str, Any],
    admin_id: int,
) -> dict[str, Any]:
    original = StructuredContent.model_validate(source_post["structured_content"])
    campaign_context = None
    if original.campaign_id:
        campaign = await content_repository.referral_campaign(original.campaign_id)
        if not campaign or campaign.get("status") != "ACTIVE":
            raise ValueError("This referral campaign is no longer active, so its post cannot be adapted.")
        if not await content_repository.referral_promotion_allowed(original.campaign_id, source_post.get("id")):
            raise ValueError("This campaign has reached its promotion limit or ended. Review the campaign before creating another post.")
        campaign_context = ReferralService.campaign_content_context(campaign)

    request = GenerationRequest(
        topic=original.topic,
        category=original.category,
        objective=original.objective,
        language="Amharic (አማርኛ)",
        alternatives=1,
        revision_feedback=(
            "Create a separate Amharic version of this post. Write natural Amharic in Ethiopic script. "
            "Preserve its purpose, claims, amounts, dates, and campaign conditions exactly. "
            "Keep any approved call to action verbatim. Do not add details."
        ),
        original_content=original,
        campaign_id=original.campaign_id,
        campaign_context=campaign_context,
    )
    created = await generator.generate(request, admin_id)
    if not created:
        raise RuntimeError("The Amharic version was not saved as a draft.")
    return created[0]
