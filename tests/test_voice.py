"""Voice messages: activation, decoding, speech-to-text and sanitized failures."""

import asyncio
import shutil
from dataclasses import replace
from unittest.mock import ANY, AsyncMock, patch

import pytest
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.signal_messenger_rest.assist import MAX_INPUT
from custom_components.signal_messenger_rest.const import (
    EVENT_MESSAGE,
    MAX_ATTACHMENT_BYTES,
)
from custom_components.signal_messenger_rest.voice import (
    BYTES_PER_SECOND,
    CHUNK_BYTES,
    MAX_VOICE_SECONDS,
    VOICE_TEXT,
    VoiceError,
    decode,
    transcribe,
    voice_text,
)

from .test_assist import ASSIST, MESSAGE, TARGET, drain, runtime  # noqa: F401

VOICE_TARGET = "custom_components.signal_messenger_rest.assist.voice_text"
RECORDING = {
    "id": "synthetic.aac",
    "contentType": "audio/aac",
    "size": 4096,
    "voice_note": True,
}
VOICE = replace(MESSAGE, text="", attachments=[RECORDING])
SETTINGS = {**ASSIST, "direct_mode": "all", "voice_messages": True}
FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg is not installed")


async def test_voice_message_is_answered_like_text(runtime, hass):  # noqa: F811
    events = async_capture_events(hass, EVENT_MESSAGE)
    runtime.assist.settings = SETTINGS
    with (
        patch(VOICE_TARGET, new_callable=AsyncMock, return_value="turn it on") as voice,
        patch(TARGET, new_callable=AsyncMock, return_value=("Done.", "conv-1")) as run,
    ):
        runtime.receive_message(VOICE)
        runtime.receive_message(VOICE)
        runtime.receive_message(replace(MESSAGE, text="and off", timestamp=1001))
        await drain(runtime)
    voice.assert_awaited_once_with(
        hass, runtime.client, "synthetic.aac", "test-pipeline", None
    )
    assert [call.args[2:] for call in run.await_args_list] == [
        ("turn it on", None),
        ("and off", "conv-1"),
    ]
    # Only the reply to the recording repeats what was heard.
    assert [call.args for call in runtime.send_message.await_args_list] == [
        (["alice"], 'Heard: "turn it on"\n\nDone.'),
        (["alice"], "Done."),
    ]
    assert runtime.assist.completed == 2
    assert not events


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({**SETTINGS, "voice_messages": False}, VOICE),
        ({**SETTINGS, "direct_mode": "prefix"}, VOICE),
        ({**SETTINGS, "enabled": False}, VOICE),
        (SETTINGS, replace(VOICE, sender_uuid="stranger", sender_number="+999")),
        (
            SETTINGS,
            replace(VOICE, conversation_kind="group", conversation_id="group.test"),
        ),
        (SETTINGS, replace(VOICE, attachments=[{**RECORDING, "voice_note": False}])),
        (SETTINGS, replace(VOICE, attachments=[{"id": "music.mp3"}])),
        (SETTINGS, replace(VOICE, attachments=[{"voice_note": True}])),
        (SETTINGS, replace(VOICE, attachments=[RECORDING, RECORDING])),
    ],
)
async def test_other_attachments_and_modes_are_left_alone(
    runtime,  # noqa: F811
    settings,
    message,
):
    runtime.assist.settings = settings
    with patch(VOICE_TARGET, new_callable=AsyncMock) as voice:
        assert not runtime.assist.handle(message)
        voice.assert_not_awaited()


async def test_failed_pipeline_still_shows_what_was_heard(runtime, hass, caplog):  # noqa: F811
    from custom_components.signal_messenger_rest.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    runtime.assist.settings = SETTINGS
    with (
        patch(
            VOICE_TARGET, new_callable=AsyncMock, return_value="unlock\nthe  garage"
        ) as voice,
        patch(TARGET, new_callable=AsyncMock, side_effect=RuntimeError("private")),
    ):
        runtime.assist.handle(VOICE)
        await drain(runtime)
    voice.assert_awaited_once()
    reply = runtime.send_message.await_args.args[1]
    assert reply.startswith('Heard: "unlock the garage"\n\nAssist could not complete')
    assert "private" not in reply
    assert runtime.assist.last_error == "pipeline_failed"
    assert "garage" not in caplog.text
    assert "garage" not in str(
        await async_get_config_entry_diagnostics(hass, runtime.entry)
    )


@pytest.mark.parametrize("reason", list(VOICE_TEXT))
async def test_failure_is_explained_and_keeps_conversation(runtime, reason):  # noqa: F811
    runtime.assist.settings = SETTINGS
    with (
        patch(VOICE_TARGET, new_callable=AsyncMock, side_effect=VoiceError(reason)),
        patch(TARGET, new_callable=AsyncMock, return_value=("Done.", "conv-1")) as run,
    ):
        runtime.assist.handle(replace(MESSAGE, text="first"))
        runtime.assist.handle(replace(VOICE, timestamp=1001))
        runtime.assist.handle(replace(MESSAGE, text="second", timestamp=1002))
        await drain(runtime)
    assert [call.args[2:] for call in run.await_args_list] == [
        ("first", None),
        ("second", "conv-1"),
    ]
    assert runtime.send_message.await_args_list[1].args == (
        ["alice"],
        VOICE_TEXT[reason],
    )
    assert (runtime.assist.failed, runtime.assist.last_error) == (1, "voice_failed")


async def test_overlong_transcript_and_recording(runtime):  # noqa: F811
    runtime.assist.settings = SETTINGS
    huge = {**RECORDING, "size": MAX_ATTACHMENT_BYTES + 1}
    with (
        patch(
            VOICE_TARGET, new_callable=AsyncMock, return_value="x" * (MAX_INPUT + 1)
        ) as voice,
        patch(TARGET, new_callable=AsyncMock) as run,
    ):
        assert runtime.assist.handle(VOICE)
        assert runtime.assist.handle(replace(VOICE, timestamp=1001, attachments=[huge]))
        await drain(runtime)
        voice.assert_awaited_once()
        run.assert_not_awaited()
    assert {call.args[1] for call in runtime.send_message.await_args_list} == {
        VOICE_TEXT["too_long"]
    }
    assert runtime.assist.rejected["voice_oversized"] == 1


@pytest.mark.parametrize(
    ("mode", "answered"),
    [
        ("json-rpc", True),
        ("json-rpc-native", True),
        ("normal", False),
        ("native", False),
    ],
)
async def test_only_json_rpc_modes_answer(runtime, hass, mode, answered):  # noqa: F811
    hass.config_entries.async_update_entry(
        runtime.entry, options={**runtime.entry.options, "allowed_senders": ["alice"]}
    )
    events = async_capture_events(hass, EVENT_MESSAGE)
    runtime.client.mode = mode
    runtime.assist.settings = SETTINGS
    with (
        patch(VOICE_TARGET, new_callable=AsyncMock, return_value="turn it on") as voice,
        patch(TARGET, new_callable=AsyncMock, return_value=("Done.", "conv-1")) as run,
    ):
        runtime.receive_message(VOICE)
        await drain(runtime)
    assert runtime.assist.voice_enabled is answered
    assert voice.await_count == run.await_count == int(answered)
    # Otherwise it stays an ordinary message that automations can handle.
    assert len(events) == int(not answered)


async def test_private_error_details_are_dropped(hass):
    client = AsyncMock()
    client.attachment.side_effect = RuntimeError("private detail")
    with pytest.raises(VoiceError) as caught:
        await voice_text(hass, client, "synthetic.aac", "pipeline")
    assert caught.value.reason == "failed"
    assert caught.value.__suppress_context__
    assert "private" not in str(caught.value)


async def test_deadline_covers_download(hass):
    async def never(_):
        await asyncio.Event().wait()

    client = AsyncMock()
    client.attachment.side_effect = never
    with (
        patch("custom_components.signal_messenger_rest.voice.VOICE_TIMEOUT", 0.01),
        pytest.raises(VoiceError, match="failed"),
    ):
        await voice_text(hass, client, "synthetic.aac", "pipeline")


async def record(*arguments):
    """Produce a synthetic recording with FFmpeg's own signal generator."""
    process = await asyncio.create_subprocess_exec(
        FFMPEG,
        *("-nostdin", "-loglevel", "error", "-y", "-f", "lavfi"),
        *arguments,
        stdout=asyncio.subprocess.PIPE,
    )
    output, _ = await process.communicate()
    assert process.returncode == 0
    return output


@pytest.fixture
async def ffmpeg(hass):
    assert await async_setup_component(hass, "ffmpeg", {"ffmpeg": {}})


@needs_ffmpeg
@pytest.mark.parametrize(
    ("suffix", "options"),
    [
        ("aac", ("-c:a", "aac", "-ar", "44100")),
        # The index of an ordinary MP4 file is at its end.
        ("m4a", ("-c:a", "aac", "-ar", "48000", "-ac", "2")),
        ("mp3", ("-ar", "44100")),
    ],
)
async def test_decode_recording(hass, ffmpeg, tmp_path, suffix, options):
    path = tmp_path / f"synthetic.{suffix}"
    await record("-i", "sine=frequency=440:duration=2", *options, str(path))
    audio = await decode(hass, path.read_bytes())
    assert len(audio) % 2 == 0
    assert 1.9 < len(audio) / BYTES_PER_SECOND < 2.2
    assert any(audio)


@needs_ffmpeg
async def test_decode_rejects_other_input(hass, ffmpeg, tmp_path):
    secret = tmp_path / "other.wav"
    await record("-i", "sine=duration=1", str(secret))
    playlist = f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{secret}\n"
    listing = f"ffconcat version 1.0\nfile '{secret}'\n"
    for data in (b"not audio", b"", playlist.encode(), listing.encode()):
        with pytest.raises(VoiceError, match="failed"):
            await decode(hass, data)


@needs_ffmpeg
async def test_decode_limits_duration(hass, ffmpeg):
    async def silence(seconds):
        return await record(
            *("-i", f"anullsrc=r=8000:cl=mono:d={seconds}", "-f", "wav", "pipe:1")
        )

    exact = await decode(hass, await silence(MAX_VOICE_SECONDS))
    assert len(exact) == MAX_VOICE_SECONDS * BYTES_PER_SECOND
    with pytest.raises(VoiceError, match="too_long"):
        await decode(hass, await silence(MAX_VOICE_SECONDS * 3))


async def test_decode_stops_ffmpeg_when_cancelled(hass, ffmpeg, tmp_path):
    script = tmp_path / "ffmpeg"
    script.write_text("#!/bin/sh\nexec sleep 60\n")
    script.chmod(0o700)
    started = []
    create = asyncio.create_subprocess_exec

    async def spawn(*args, **kwargs):
        started.append(await create(*args, **kwargs))
        return started[-1]

    with (
        patch("homeassistant.components.ffmpeg.get_ffmpeg_manager") as manager,
        patch("asyncio.create_subprocess_exec", spawn),
        pytest.raises(TimeoutError),
    ):
        manager.return_value.binary = str(script)
        async with asyncio.timeout(0.2):
            await decode(hass, b"synthetic")
    assert started[0].returncode is not None


async def setup_pipeline(hass, result):
    """Set up the real pipeline with a synthetic speech-to-text provider."""
    from homeassistant.components import stt
    from homeassistant.components.assist_pipeline.pipeline import (
        async_get_pipelines,
        async_update_pipeline,
    )

    class Provider(stt.Provider):
        supported_languages = ["en", "nl"]
        supported_formats = [stt.AudioFormats.WAV]
        supported_codecs = [stt.AudioCodecs.PCM]
        supported_bit_rates = [stt.AudioBitRates.BITRATE_16]
        supported_sample_rates = [stt.AudioSampleRates.SAMPLERATE_16000]
        supported_channels = [stt.AudioChannels.CHANNEL_MONO]
        received = b""
        language = None

        async def async_process_audio_stream(self, metadata, stream):
            self.language = metadata.language
            async for chunk in stream:
                self.received += chunk
            if isinstance(result, Exception):
                raise result
            return result

    assert await async_setup_component(hass, "homeassistant", {})
    with patch(
        "homeassistant.components.ffmpeg.FFmpegManager.async_get_version",
        new_callable=AsyncMock,
        return_value=("test", 6),
    ):
        assert await async_setup_component(hass, "assist_pipeline", {})
    provider = Provider()
    provider.hass = hass
    provider.name = "synthetic"
    hass.data[stt.DATA_PROVIDERS]["synthetic"] = provider
    pipeline = async_get_pipelines(hass)[0]
    await async_update_pipeline(
        hass, pipeline, stt_engine="synthetic", stt_language="nl"
    )
    return pipeline.id, provider


async def test_real_pipeline_transcribes_the_whole_recording(hass):
    from homeassistant.components.stt import SpeechResult, SpeechResultState

    pipeline_id, provider = await setup_pipeline(
        hass, SpeechResult(" Synthetic request ", SpeechResultState.SUCCESS)
    )
    # Speech, a long pause, speech again: a pause must not end the request.
    speech = b"\x00\x20\x00\xe0" * (BYTES_PER_SECOND // 4)
    audio = speech + bytes(BYTES_PER_SECOND * 3) + speech + b"\x01\x00" * 7
    assert len(audio) % CHUNK_BYTES
    assert await transcribe(hass, pipeline_id, audio) == "Synthetic request"
    assert provider.received.startswith(audio)
    assert len(provider.received) - len(audio) < CHUNK_BYTES
    assert provider.language == "nl"


@pytest.mark.parametrize(
    ("text", "state", "reason"),
    [
        ("", "success", "no_speech"),
        ("   ", "success", "no_speech"),
        (None, "error", "failed"),
    ],
)
async def test_real_pipeline_without_usable_text(hass, text, state, reason):
    from homeassistant.components.stt import SpeechResult, SpeechResultState

    pipeline_id, _ = await setup_pipeline(
        hass, SpeechResult(text, SpeechResultState(state))
    )
    with pytest.raises(VoiceError, match=reason):
        await transcribe(hass, pipeline_id, bytes(CHUNK_BYTES))


async def test_real_pipeline_errors_and_missing_engine(hass):
    from homeassistant.components.assist_pipeline.pipeline import (
        async_get_pipeline,
        async_update_pipeline,
    )

    pipeline_id, _ = await setup_pipeline(hass, RuntimeError("private detail"))
    with pytest.raises(VoiceError, match="failed"):
        await transcribe(hass, pipeline_id, bytes(CHUNK_BYTES))
    await async_update_pipeline(
        hass,
        async_get_pipeline(hass, pipeline_id),
        stt_engine=None,
        stt_language=None,
    )
    with pytest.raises(VoiceError, match="unavailable"):
        await transcribe(hass, pipeline_id, bytes(CHUNK_BYTES))


async def test_status_exposes_only_whether_voice_is_enabled(runtime, hass):  # noqa: F811
    from custom_components.signal_messenger_rest.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    assert not (await async_get_config_entry_diagnostics(hass, runtime.entry))[
        "assist_voice_messages"
    ]
    runtime.assist.settings = SETTINGS
    with (
        patch(VOICE_TARGET, new_callable=AsyncMock, return_value="private words"),
        patch(TARGET, new_callable=AsyncMock, return_value=("Done.", ANY)),
    ):
        runtime.assist.handle(VOICE)
        await drain(runtime)
    diagnostics = await async_get_config_entry_diagnostics(hass, runtime.entry)
    assert diagnostics["assist_voice_messages"]
    assert "private" not in str(diagnostics)
    assert "synthetic" not in str(diagnostics)
