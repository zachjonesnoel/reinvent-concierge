import os

from strands.models.bedrock import BedrockModel

# Cross-Region inference profile; override with MODEL_ID (e.g. us.anthropic.claude-sonnet-5-5 or
# us.anthropic.claude-opus-5-5 if your account has Anthropic models enabled in Bedrock).
DEFAULT_MODEL_ID = "us.amazon.nova-2-lite-v1:0"


def load_model() -> BedrockModel:
    """Get Bedrock model client using the runtime's IAM role."""
    return BedrockModel(model_id=os.environ.get("MODEL_ID", DEFAULT_MODEL_ID), max_tokens=8000)
