from __future__ import annotations

import logging
import secrets
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from uuid import UUID

from app.ai.schemas import GenerationRequest, StructuredContent
from app.marketing.formatter import format_content
from app.marketing.reviewer import ContentReviewer

logger = logging.getLogger(__name__)


async def create_discount_promotion(
    services: dict[str, Any], admin_id: int, discount_percent: Decimal, reason: str,
) -> dict[str, Any]:
    """Create one promo code and one AI promotion draft, then activate the code."""
    config = services["config"]
    if config.demo_mode:
        raise ValueError("Coin discount sessions are disabled in this free personal demo.")
    try:
        percent = Decimal(str(discount_percent)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Enter a valid discount percentage.") from exc
    if not percent.is_finite() or percent <= 0 or percent >= 100:
        raise ValueError("Discount must be greater than 0 and less than 100 percent.")
    reason = reason.strip()
    if not 3 <= len(reason) <= 500:
        raise ValueError("Enter a reason between 3 and 500 characters.")

    wallet = services["wallet"]
    content = services["content"]
    settings = services["settings"]
    session = await wallet.begin_discount_session(
        f"COIN-{secrets.token_hex(5).upper()}", percent, reason, admin_id,
    )
    session_id = UUID(str(session["id"]))
    draft_id: UUID | None = None
    try:
        topic = (
            f"System coin top-ups: {percent:.2f}% off with code {session['promo_code']}. "
            f"Reason: {reason[:140]}. Valid until admin ends it; invent no dates or terms."
        )
        generated = await services["generator"].generate(GenerationRequest(
            topic=topic,
            category="coin_promotions",
            objective="Promote a coin top-up discount",
            language="English",
            alternatives=1,
        ), admin_id)
        if not generated:
            raise RuntimeError("The AI did not return a promotion draft.")

        draft_id = UUID(str(generated[0]["id"]))
        promo_post = await content.get_post(draft_id)
        if not promo_post:
            raise RuntimeError("The AI promotion draft could not be loaded for review.")
        structured_promo = StructuredContent.model_validate(promo_post["structured_content"])
        promo_text = " ".join((
            structured_promo.title, structured_promo.topic, structured_promo.hook,
            structured_promo.body, structured_promo.call_to_action or "",
        )).upper()
        compact_percent = f"{format(percent.normalize(), 'f')}%"
        exact_percent = f"{percent:.2f}%"
        if session["promo_code"] not in promo_text or (
            compact_percent not in promo_text and exact_percent not in promo_text
        ):
            exact_terms = (
                f"🎟 Promo code: {session['promo_code']} · Save {percent:.2f}% on system coin top-ups. "
                "The offer stays active until the administrator ends the discount session."
            )
            revised_promo = structured_promo.model_copy(update={
                "body": f"{structured_promo.body.rstrip()}\n\n{exact_terms}"
            })
            strategy = await settings.active_strategy() or {}
            quality_review = ContentReviewer().review(
                revised_promo, strategy, await content.recent_summaries(),
            )
            revised_json = revised_promo.model_dump(mode="json")
            generated[0] = await content.save_revision(
                draft_id, revised_json,
                "\n\n---\n\n".join(format_content(revised_json)),
                "Append exact coin discount terms", promo_post.get("provider_key") or "gemini",
                promo_post.get("model_id") or "manual", admin_id, quality_review,
            )

        active = await wallet.activate_discount_session(session_id, draft_id)
        try:
            await settings.audit(
                admin_id, "coin_discount_session_created", "coin_discount_session", str(session_id),
                metadata={
                    "promo_code": session["promo_code"],
                    "discount_percent": str(percent),
                    "content_post_id": str(draft_id),
                },
            )
        except Exception as audit_error:
            logger.warning("Coin discount session audit event could not be saved (%s)", type(audit_error).__name__)
        return {"session": active, "promotion_post": generated[0]}
    except Exception as exc:
        try:
            await wallet.fail_discount_session(session_id, draft_id)
        except Exception:
            logger.exception("Could not close a failed coin discount generation session")
        if isinstance(exc, ValueError):
            raise
        logger.warning("Coin promo draft generation failed (%s)", type(exc).__name__)
        raise ValueError("The promotion could not be generated, so this promo code was not activated. Check AI settings and retry.") from exc
