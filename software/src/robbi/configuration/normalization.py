"""Existing provider and wake-engine aliases, shared by startup and edits."""

OPENAI_TTS_MODEL = "gpt-realtime-2.1-mini"
OPENAI_TTS_VOICES = (
    "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar",
)


def normalize_openai_tts_model(raw: str | None) -> str:
    model = (raw or "").strip()
    if not model or model in {"tts-1", "tts-1-hd", "gpt-4o-mini-tts"} or model.startswith("gpt-4o-mini-tts-"):
        return OPENAI_TTS_MODEL
    return model


def normalize_openai_tts_voice(raw: str | None) -> str:
    voice = (raw or "").strip() or "alloy"
    # These Speech API voices are absent from the Realtime voice catalog.
    return {"fable": "ash", "nova": "coral", "onyx": "cedar"}.get(voice, voice)


def normalize_provider(raw: str) -> str:
    value = (raw or "openai").strip().lower().replace("_", "-")
    aliases = {
        "openai": "openai",
        "alibaba": "alibaba",
        "openrouter": "openrouter",
        "local": "local",
        "lan": "local",
        "lm-studio": "local",
        "lmstudio": "local",
        "gemini": "gemini",
        "google": "gemini",
        "google-ai": "gemini",
        "googleai": "gemini",
        "elevenlabs": "elevenlabs",
        "bailian": "alibaba",
        "dashscope": "alibaba",
        "coding-plan": "alibaba",
        "alibaba-coding-plan": "alibaba",
    }
    return aliases.get(value, "openai")


def normalize_wake_engine(raw: str) -> str:
    value = (raw or "auto").strip().lower().replace("-", "_")
    aliases = {
        "auto": "auto",
        "nanowakeword": "nanowakeword",
        "nano_wakeword": "nanowakeword",
        "nanowake": "nanowakeword",
        "local_wake": "local_wake",
        "localwake": "local_wake",
        "stt": "stt",
        "cloud_stt": "stt",
    }
    return aliases.get(value, "auto")


def normalize_reasoning_effort(raw):
    value = str(raw or "").strip().lower()
    if value not in {"", "none", "minimal", "low", "medium", "high", "xhigh", "max"}:
        raise ValueError("Unknown reasoning effort")
    return value
