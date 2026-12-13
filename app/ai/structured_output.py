from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError


SchemaModel = TypeVar("SchemaModel", bound=BaseModel)


def _json_text(value: str) -> str:
    text = value.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3].strip()
        if text.lower().startswith("json\n"):
            text = text[5:].strip()
    return text


async def generate_validated_structured(
    provider: Any,
    *,
    model_id: str,
    system_prompt: str,
    user_prompt: str,
    max_output_tokens: int,
    parameters: dict[str, Any],
    response_schema: type[SchemaModel],
) -> tuple[Any, SchemaModel]:
    """Validate provider JSON and give it one schema-guided correction attempt."""
    response = await provider.generate_structured(
        model_id=model_id, system_prompt=system_prompt, user_prompt=user_prompt,
        max_output_tokens=max_output_tokens, parameters=parameters, response_schema=response_schema,
    )
    try:
        return response, response_schema.model_validate_json(_json_text(response.text))
    except (ValueError, ValidationError):
        repair_response = await provider.generate_structured(
            model_id=model_id,
            system_prompt="Repair the supplied result into valid JSON that matches the required response schema. Return JSON only.",
            user_prompt=(
                "Return a corrected JSON object matching this schema. Do not add facts or fields.\n"
                f"Schema:\n{response_schema.model_json_schema()}\n\n"
                f"Invalid response:\n{response.text[:12000]}"
            ),
            max_output_tokens=max_output_tokens,
            parameters=parameters,
            response_schema=response_schema,
        )
        try:
            return repair_response, response_schema.model_validate_json(_json_text(repair_response.text))
        except (ValueError, ValidationError) as second_error:
            raise ValueError("The selected model returned structured data that did not match the required schema after one repair attempt.") from second_error
