import base64
from contextlib import contextmanager
import io
import json
import wave

import pytest
import yaml

from robbi.configuration.resolution import resolve_document, resolve_settings
from robbi.engine import llm, realtime_speech
from robbi.setup.configuration import new_config


MODEL = "gpt-realtime-2.1-mini"
PCM = b"\x01\x00\xfe\xff\x02\x00"


@pytest.mark.parametrize("retired", ["tts-1", "tts-1-hd", "gpt-4o-mini-tts-2025-12-15"])
def test_retired_openai_models_migrate_from_yaml_and_environment(retired):
    config = {"tts": {"provider": "openai", "model": retired, "voice": "onyx"}}
    assert new_config()["tts"]["model"] == MODEL
    effective = resolve_document(config, {})["tts"]
    assert effective["model"] == MODEL
    assert effective["voice"] == "cedar"
    assert resolve_settings({}, {"ROBBI_TTS_MODEL": retired}).tts_model == MODEL
    for provider in ("local", "elevenlabs"):
        value = resolve_settings({}, {"ROBBI_TTS_PROVIDER": provider, "ROBBI_TTS_MODEL": retired})
        assert value.tts_model == retired


def test_live_openai_edit_saves_current_model_and_voice(tmp_path, monkeypatch):
    from robbi.configuration import settings as config

    target = tmp_path / "settings.yaml"
    target.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_FILE", target)
    monkeypatch.setattr(config, "CONFIG_SOURCE", target)
    monkeypatch.setattr(config.settings, "tts_provider", "local")
    monkeypatch.setattr(config.settings, "tts_model", "tts-1")
    monkeypatch.setattr(config.settings, "tts_voice", "nova")

    snapshot = config.update_settings_from_payload({"tts": {"provider": "openai"}})

    assert yaml.safe_load(target.read_text(encoding="utf-8"))["tts"] == {
        "provider": "openai", "model": MODEL, "voice": "coral",
    }
    assert snapshot["values"]["tts"]["model"] == MODEL
    assert snapshot["options"]["tts_models"]["openai"] == [MODEL]


def completed_audio(pcm=PCM):
    return [
        {"type": "response.output_audio.delta", "delta": base64.b64encode(pcm).decode("ascii")},
        {"type": "response.done", "response": {"status": "completed"}},
    ]


@pytest.fixture
def speech(monkeypatch):
    websocket_client = pytest.importorskip("websockets.sync.client")
    monkeypatch.setattr(llm.settings, "tts_provider", "openai")
    monkeypatch.setattr(llm.settings, "tts_model", "tts-1")
    monkeypatch.setattr(llm.settings, "tts_voice", "alloy")
    monkeypatch.setattr(llm.settings, "openai_api_key", "fixture-key")
    monkeypatch.setattr(llm.settings, "openai_base_url", "")
    client = llm.LLMClient(None, None)
    requests, connections = [], []

    def set_events(events):
        pending = iter([{"type": "session.created"}, *events])

        class Connection:
            def recv(self, timeout):
                assert 0 < timeout <= llm.settings.network_request_timeout_s
                event = next(pending)
                if isinstance(event, Exception):
                    raise event
                return json.dumps(event)

            def send(self, request):
                requests.append(json.loads(request))

        @contextmanager
        def connect(url, **kwargs):
            connections.append((url, kwargs))
            yield Connection()

        monkeypatch.setattr(websocket_client, "connect", connect)

    set_events(completed_audio())
    try:
        yield client, set_events, requests, connections
    finally:
        client.shutdown()


def test_openai_speech_uses_realtime_and_returns_wav(speech):
    client, set_events, requests, connections = speech
    set_events([*completed_audio(PCM[:2])[:1], *completed_audio(PCM[2:])])
    text = "Is that Zürich?"
    with wave.open(io.BytesIO(client.synthesize(text)), "rb") as audio:
        assert (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (24000, 1, 2)
        assert audio.readframes(audio.getnframes()) == PCM

    [(url, options)] = connections
    assert url == f"wss://api.openai.com/v1/realtime?model={MODEL}"
    assert options["additional_headers"] == {"Authorization": "Bearer fixture-key"}
    [request] = requests
    assert request["type"] == "response.create"
    response = request["response"]
    assert response["conversation"] == "none" and response["tool_choice"] == "none"
    assert response["output_modalities"] == ["audio"]
    assert response["audio"]["output"] == {"voice": "alloy", "format": {"type": "audio/pcm", "rate": 24000}}
    assert response["input"] == [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}]


def test_elevenlabs_only_uses_realtime_if_its_audio_fails(speech, monkeypatch):
    client, _, requests, connections = speech
    monkeypatch.setattr(llm.settings, "tts_provider", "elevenlabs")
    monkeypatch.setattr(llm.settings, "tts_model", "some-other-provider-model")
    monkeypatch.setattr(llm.settings, "openai_base_url", "https://tts.example.test/api/v1/")
    monkeypatch.setattr(client, "_synthesize_elevenlabs", lambda _: b"elevenlabs-wave")
    assert client.synthesize("Hello") == b"elevenlabs-wave"
    assert connections == []

    def failed(_):
        client._provider_context.error = "ElevenLabs unavailable"
        return b""

    monkeypatch.setattr(client, "_synthesize_elevenlabs", failed)
    assert client.synthesize("Hello").startswith(b"RIFF")
    assert connections[0][0] == f"wss://tts.example.test/api/v1/realtime?model={MODEL}"
    assert requests[0]["response"]["audio"]["output"]["voice"] == "alloy"
    assert not client.status()["last_error"]


@pytest.mark.parametrize("events,expected", [
    ([{"type": "error", "error": {"message": "PRIVATE-PROVIDER-DATA"}}], "rejected"),
    ([{"type": "response.output_audio.delta", "delta": "!invalid!"}], "invalid speech"),
    ([completed_audio()[0], {"type": "response.done", "response": {"status": "cancelled"}}], "did not complete"),
    ([completed_audio()[1]], "no complete PCM"),
    ([TimeoutError("PRIVATE-PROVIDER-DATA")], "timed out"),
])
def test_realtime_failure_stays_silent_and_reports_safe_error(speech, events, expected):
    client, set_events, _, _ = speech
    set_events(events)
    assert client.synthesize("Hello") == b""
    error = client.status()["last_error"]
    assert expected in error
    assert "PRIVATE-PROVIDER-DATA" not in error


def test_realtime_refuses_oversized_audio(speech, monkeypatch):
    client, _, _, _ = speech
    monkeypatch.setattr(realtime_speech, "MAX_PCM_BYTES", len(PCM) - 1)
    assert client.synthesize("Hello") == b""
    assert "audio limit" in client.status()["last_error"]
