"""Turn one recorded Signal voice message into text with the pipeline's own STT."""

import asyncio
import tempfile
from contextlib import suppress

from homeassistant.core import Context
from homeassistant.helpers import chat_session

SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2
CHUNK_BYTES = BYTES_PER_SECOND // 10
MAX_VOICE_SECONDS = 120
VOICE_TIMEOUT = 60
# Containers used by Signal clients. Playlist-like formats, which can refer to
# other files or addresses, are deliberately not accepted.
AUDIO_FORMATS = "aac,mov,mp4,m4a,mp3,ogg,matroska,webm,wav,caf,amr"
VOICE_TEXT = {
    "too_long": "This voice message is too long. Keep it within 2 minutes and send it again. It was not executed.",
    "no_speech": "No speech was recognized in this voice message. It was not executed. Please try again.",
    "unavailable": "The selected Assist pipeline has no speech-to-text, so voice messages cannot be used. It was not executed.",
    "failed": "This voice message could not be processed. It was not executed. Please try again or send text.",
}


class VoiceError(Exception):
    """A sanitized reason why a voice message did not become text."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _open_recording(data):
    """Hold the recording in an unnamed file, which vanishes when closed."""
    # The caller closes it. MP4 recordings can keep their index at the end, so
    # the decoder has to be able to seek; a pipe would not do.
    file = tempfile.TemporaryFile()  # noqa: SIM115
    file.write(data)
    file.flush()
    file.seek(0)
    return file


async def decode(hass, data):
    """Convert a recording to 16 kHz mono 16-bit PCM with Home Assistant's FFmpeg."""
    from homeassistant.components.ffmpeg import get_ffmpeg_manager

    binary = get_ffmpeg_manager(hass).binary
    recording = await hass.async_add_executor_job(_open_recording, data)
    try:
        process = await asyncio.create_subprocess_exec(
            binary,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "quiet",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            AUDIO_FORMATS,
            "-i",
            "/dev/stdin",
            "-map",
            "0:a:0",
            # One extra second is enough to notice a recording above the limit.
            "-t",
            str(MAX_VOICE_SECONDS + 1),
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "s16le",
            "pipe:1",
            stdin=recording,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            audio, _ = await process.communicate()
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
    finally:
        recording.close()
    if process.returncode or not audio:
        raise VoiceError("failed")
    if len(audio) > MAX_VOICE_SECONDS * BYTES_PER_SECOND:
        raise VoiceError("too_long")
    return audio


async def transcribe(hass, pipeline_id, audio, conversation_id=None):
    """Run only the speech-to-text stage of the selected pipeline."""
    from homeassistant.components import stt
    from homeassistant.components.assist_pipeline.pipeline import (
        AudioSettings,
        PipelineEventType,
        PipelineInput,
        PipelineRun,
        PipelineStage,
        async_get_pipeline,
    )

    pipeline = async_get_pipeline(hass, pipeline_id)
    if pipeline.stt_engine is None:
        raise VoiceError("unavailable")
    text = None
    error = None

    def on_event(event):
        nonlocal text, error
        if event.type == PipelineEventType.STT_END:
            text = (event.data or {}).get("stt_output", {}).get("text")
        elif event.type == PipelineEventType.ERROR:
            error = (event.data or {}).get("code")

    async def stream():
        for start in range(0, len(audio), CHUNK_BYTES):
            # Home Assistant drops an incomplete final chunk; fill it with silence.
            yield audio[start : start + CHUNK_BYTES].ljust(CHUNK_BYTES, b"\0")

    with chat_session.async_get_chat_session(hass, conversation_id) as session:
        run = PipelineRun(
            hass=hass,
            context=Context(),
            pipeline=pipeline,
            start_stage=PipelineStage.STT,
            end_stage=PipelineStage.STT,
            event_callback=on_event,
            # A recording is complete: a pause in it does not end the request.
            audio_settings=AudioSettings(is_vad_enabled=False),
        )
        await PipelineInput(
            run=run,
            session=session,
            stt_metadata=stt.SpeechMetadata(
                # Home Assistant replaces this with the pipeline's STT language.
                language=pipeline.stt_language or pipeline.language,
                format=stt.AudioFormats.WAV,
                codec=stt.AudioCodecs.PCM,
                bit_rate=stt.AudioBitRates.BITRATE_16,
                sample_rate=stt.AudioSampleRates.SAMPLERATE_16000,
                channel=stt.AudioChannels.CHANNEL_MONO,
            ),
            stt_stream=stream(),
        ).execute(validate=True)
    if error == "stt-no-text-recognized":
        raise VoiceError("no_speech")
    if error is not None or not isinstance(text, str):
        raise VoiceError("failed")
    if not text.strip():
        raise VoiceError("no_speech")
    return text.strip()


async def voice_text(hass, client, attachment_id, pipeline_id, conversation_id=None):
    """Fetch, decode and transcribe one recording within a single deadline."""
    try:
        async with asyncio.timeout(VOICE_TIMEOUT):
            data = await client.attachment(attachment_id)
            return await transcribe(
                hass, pipeline_id, await decode(hass, data), conversation_id
            )
    except VoiceError:
        raise
    except Exception:
        # Backend, decoder and provider errors can contain private details.
        raise VoiceError("failed") from None
