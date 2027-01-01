"""Ask the model named by `analysis_services.openai_analysis_service.summary`.

Any server speaking the OpenAI chat-completions protocol works, via `base_url`.
Kept apart from the obj analysis service, which cannot carry a GcnEvent.
"""

__all__ = [
    "resolve_llm_settings",
    "summarize",
    "summarizer_configured",
    "synthesize_speech",
    "tts_configured",
    "user_summarizer",
]

import copy

from baselayer.app.env import load_env
from baselayer.log import make_log

env, cfg = load_env()
log = make_log("summarize")

SYSTEM_PROMPT = "You are an authoritative expert in astronomical time-domain research."


def _config():
    return copy.deepcopy(cfg["analysis_services.openai_analysis_service.summary"]) or {}


def _tts_config():
    return copy.deepcopy(cfg.get("analysis_services.openai_analysis_service.tts")) or {}


def _assistant_config():
    return copy.deepcopy(cfg.get("app.assistant")) or {}


def _is_openai_host(base_url):
    return not base_url or "api.openai.com" in str(base_url).lower()


def resolve_llm_settings(user=None):
    """Resolve OpenAI-compatible chat settings from user prefs, summary service, or assistant."""
    user_cfg = user_summarizer(user) if user is not None else None
    if user_cfg:
        return user_cfg

    summary_cfg = _config()
    if summary_cfg.get("api_key") or summary_cfg.get("base_url"):
        return {
            **summary_cfg,
            "api_key": summary_cfg.get("api_key") or "not-needed",
            "base_url": summary_cfg.get("base_url") or None,
        }

    assistant_cfg = _assistant_config()
    if assistant_cfg.get("base_url") and assistant_cfg.get("model"):
        # Skip Anthropic's native endpoint, which does not speak OpenAI chat completions.
        if "api.anthropic.com" not in str(assistant_cfg.get("base_url")).lower():
            return {
                "api_key": assistant_cfg.get("api_key") or "not-needed",
                "base_url": assistant_cfg.get("base_url"),
                "model": assistant_cfg.get("model"),
                "temperature": 0.3,
                "max_tokens": 1600,
                "thinking": bool(assistant_cfg.get("thinking", False)),
            }
    return None


def _resolve_tts_settings(user=None):
    tts_cfg = _tts_config()
    if tts_cfg.get("api_key") or tts_cfg.get("base_url"):
        return {
            "api_key": tts_cfg.get("api_key") or "not-needed",
            "base_url": tts_cfg.get("base_url") or None,
            "model": tts_cfg.get("model") or "gpt-4o-mini-tts",
            "voice": tts_cfg.get("voice") or "coral",
        }
    llm = resolve_llm_settings(user)
    if (
        llm
        and llm.get("api_key")
        and llm.get("api_key") != "not-needed"
        and _is_openai_host(llm.get("base_url"))
    ):
        return {
            "api_key": llm["api_key"],
            "base_url": llm.get("base_url") or None,
            "model": tts_cfg.get("model") or "gpt-4o-mini-tts",
            "voice": tts_cfg.get("voice") or "coral",
        }
    return None


def tts_configured(user=None):
    """Whether an OpenAI-compatible TTS endpoint is available."""
    return _resolve_tts_settings(user) is not None


ALLOWED_TTS_VOICES = frozenset(
    {
        "alloy",
        "ash",
        "ballad",
        "coral",
        "echo",
        "fable",
        "nova",
        "onyx",
        "sage",
        "shimmer",
    }
)


def synthesize_speech(
    text,
    *,
    voice=None,
    speed=1.0,
    instructions=None,
    user=None,
    timeout=30,
):
    """Synthesize MP3 audio via an OpenAI-compatible `/audio/speech` endpoint.

    Returns ``(audio_bytes, "audio/mpeg")`` on success, or ``(None, None)`` when
    TTS is unconfigured or the upstream endpoint does not support speech.
    """
    settings = _resolve_tts_settings(user)
    if not settings or not text or not str(text).strip():
        return None, None

    chosen_voice = voice if voice in ALLOWED_TTS_VOICES else settings["voice"]
    clamped_speed = max(0.75, min(float(speed or 1.0), 1.5))
    model = settings["model"]

    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=settings["api_key"],
            base_url=settings.get("base_url") or None,
            timeout=timeout,
            max_retries=0,
        )
        kwargs = {
            "model": model,
            "voice": chosen_voice,
            "input": str(text).strip(),
            "response_format": "mp3",
            "speed": clamped_speed,
        }
        if instructions and "gpt-4o" in str(model):
            kwargs["instructions"] = instructions
        try:
            resp = client.audio.speech.create(**kwargs)
        except Exception:
            if model == "tts-1":
                raise
            # Older or self-hosted OpenAI-compatible TTS servers may only accept tts-1.
            kwargs.pop("instructions", None)
            kwargs["model"] = "tts-1"
            if chosen_voice not in {
                "alloy",
                "echo",
                "fable",
                "onyx",
                "nova",
                "shimmer",
            }:
                kwargs["voice"] = "nova"
            resp = client.audio.speech.create(**kwargs)
        audio = resp.read()
        if audio:
            return audio, "audio/mpeg"
    except Exception as e:
        log(f"speech synthesis unavailable: {e}")
    return None, None


def summarizer_configured():
    """Whether a key is set, so callers can hide an action that cannot work."""
    return bool(_config().get("api_key"))


def user_summarizer(user):
    """A user's own model settings: their key, sent only to their own base_url."""
    preferences = (getattr(user, "preferences", None) or {}).get("summary", {})
    settings = (preferences or {}).get("OpenAI") or {}
    if not settings.get("active") or not settings.get("apikey"):
        return None
    return {
        **{k: v for k, v in settings.items() if k not in ("apikey", "active")},
        "api_key": settings["apikey"],
        "base_url": settings.get("base_url") or None,
    }


def summarize(prompt, context, timeout=60, settings=None):
    """The model's summary of `context`, or None. `settings` overrides the instance's."""
    settings = settings or _config()
    api_key = settings.get("api_key")
    if not api_key:
        return None

    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=api_key,
            base_url=settings.get("base_url") or None,
            timeout=timeout,
            max_retries=0,
        )
        response = client.chat.completions.create(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"{prompt}\n'''\n{context}\n'''"},
            ],
            model=settings.get("model") or "gpt-4o-mini",
            temperature=settings.get("temperature", 0.3),
            max_tokens=settings.get("max_tokens", 350),
            top_p=settings.get("top_p", 1.0),
            extra_body=None
            if settings.get("thinking", True)
            else {"chat_template_kwargs": {"enable_thinking": False}},
        )
    except Exception as e:
        log(f"summarization failed: {e}")
        return None

    choice = response.choices[0]
    # A reasoning model spends the same budget on its reasoning, so a small
    # max_tokens can be gone before the answer starts and leave a stub that
    # reads like a summary. Refuse it rather than store half a sentence.
    if choice.finish_reason == "length":
        log(
            "summarization hit max_tokens before finishing; raise "
            "analysis_services.openai_analysis_service.summary.max_tokens "
            f"(currently {settings.get('max_tokens', 350)})"
        )
        return None

    text = (choice.message.content or "").strip()
    return text or None
