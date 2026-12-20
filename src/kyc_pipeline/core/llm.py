"""Chat model factory, so every agent builds its Azure OpenAI client the same way."""

from langchain_openai import AzureChatOpenAI

from kyc_pipeline.config import AzureOpenAISettings


def build_chat_model(settings: AzureOpenAISettings, temperature: float = 0.0) -> AzureChatOpenAI:
    # temperature=0: the same document should get the same decision every time
    return AzureChatOpenAI(
        azure_endpoint=settings.endpoint,
        api_key=settings.api_key.get_secret_value(),
        api_version=settings.api_version,
        azure_deployment=settings.chat_deployment,
        temperature=temperature,
        max_retries=3,
        timeout=60,
    )
