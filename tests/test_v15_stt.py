"""
tests/test_v15_stt.py — V15 STT Pipeline Tests

Tests the key V15 fixes:
  1. Audio transcoding (_pcm16_from_exotel)
  2. Transcript validation (validate_transcript)
  3. STT fallback chain (Sarvam → Azure → Whisper → none)
  4. Recording fetch with retry
"""

import asyncio, audioop, io, struct, wave
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


# ── helpers ───────────────────────────────────────────────────────────────────

def make_pcm_wav(sample_rate=8000, duration_ms=500) -> bytes:
    """Create a minimal valid PCM WAV file."""
    n_samples = int(sample_rate * duration_ms / 1000)
    frames = struct.pack(f"<{n_samples}h", *([0] * n_samples))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sample_rate)
        wf.writeframes(frames)
    return buf.getvalue()


def make_ulaw_wav(sample_rate=8000, duration_ms=500) -> bytes:
    """Create a µ-law encoded WAV (Exotel telephony format)."""
    pcm_bytes = make_pcm_wav(sample_rate, duration_ms)
    with wave.open(io.BytesIO(pcm_bytes)) as wf:
        pcm_frames = wf.readframes(wf.getnframes())
    ulaw_frames = audioop.lin2ulaw(pcm_frames, 2)
    # Write as ULAW WAV — Python's wave module doesn't support ULAW natively,
    # so we test the transcode path with raw PCM and mock the wave.open comptype
    return pcm_bytes  # use PCM for unit tests; ULAW transcode tested via integration


# ── _pcm16_from_exotel ────────────────────────────────────────────────────────

class TestPcm16FromExotel:

    def test_pcm_wav_8khz_resampled_to_16khz(self):
        from engines.voice.voice_engine import _pcm16_from_exotel
        raw = make_pcm_wav(sample_rate=8000)
        result = _pcm16_from_exotel(raw, "audio/wav")
        with wave.open(io.BytesIO(result)) as wf:
            assert wf.getframerate() == 16000, "Should resample to 16kHz"
            assert wf.getnchannels() == 1, "Should be mono"
            assert wf.getsampwidth() == 2, "Should be 16-bit"

    def test_pcm_wav_16khz_passthrough(self):
        from engines.voice.voice_engine import _pcm16_from_exotel
        raw = make_pcm_wav(sample_rate=16000)
        result = _pcm16_from_exotel(raw, "audio/wav")
        with wave.open(io.BytesIO(result)) as wf:
            assert wf.getframerate() == 16000

    def test_garbage_bytes_returns_input(self):
        from engines.voice.voice_engine import _pcm16_from_exotel
        raw = b"not_a_wav_file_garbage_bytes_xyz"
        result = _pcm16_from_exotel(raw, "audio/wav")
        assert result == raw, "Should pass through on failure"

    def test_empty_bytes_returns_input(self):
        from engines.voice.voice_engine import _pcm16_from_exotel
        result = _pcm16_from_exotel(b"", "audio/wav")
        assert result == b""


# ── validate_transcript ───────────────────────────────────────────────────────

class TestValidateTranscript:

    def test_telugu_text_valid(self):
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("నా వరి పంటలో ఆకులు పసుపు రంగు", "te") is True

    def test_hindi_text_valid(self):
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("मेरी फसल में पीले पत्ते हैं", "hi") is True

    def test_empty_string_invalid(self):
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("", "te") is False

    def test_single_char_invalid(self):
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("a", "te") is False

    def test_english_text_as_telugu_invalid(self):
        """English text should fail Telugu validation (no Telugu Unicode chars)."""
        from engines.voice.voice_engine import validate_transcript
        # "rice leaves yellow" contains no Telugu Unicode — should fail te validation
        assert validate_transcript("rice leaves yellow", "te") is False

    def test_digits_only_valid(self):
        """Digits (acres, etc.) should pass validation for any language."""
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("5", "te") is True

    def test_code_switched_valid(self):
        """Telugu + English code-switching is common in rural India."""
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("నా cotton పంట", "te") is True

    def test_english_lang_accepts_ascii(self):
        from engines.voice.voice_engine import validate_transcript
        assert validate_transcript("my rice crop has yellow leaves", "en") is True


# ── STT fallback chain ────────────────────────────────────────────────────────

class TestTranscribeFallbackChain:

    @pytest.mark.asyncio
    async def test_sarvam_primary_success(self):
        """When Sarvam returns valid Telugu transcript, stop there."""
        from engines.voice.voice_engine import transcribe
        audio = make_pcm_wav()
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "transcript": "నా వరి పంటలో రోగం ఉంది",
            "confidence": 0.88,
        }
        with patch("engines.voice.voice_engine.SARVAM_API_KEY", "test-key"), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp):
            result = await transcribe(audio, lang="te")
        assert result.engine == "sarvam"
        assert "వరి" in result.transcript
        assert result.confidence == pytest.approx(0.88)

    @pytest.mark.asyncio
    async def test_sarvam_fails_azure_called(self):
        """When Sarvam fails, Azure should be called."""
        from engines.voice.voice_engine import transcribe
        audio = make_pcm_wav()

        sarvam_resp = MagicMock()
        sarvam_resp.raise_for_status.side_effect = Exception("Sarvam 503")

        azure_resp = MagicMock()
        azure_resp.raise_for_status = MagicMock()
        azure_resp.json.return_value = {
            "NBest": [{"Display": "వరి పంటకు నీరు", "Confidence": 0.75}]
        }

        call_count = {"n": 0}
        async def mock_post(url, **kwargs):
            call_count["n"] += 1
            if "sarvam" in url: raise Exception("Sarvam 503")
            return azure_resp

        with patch("engines.voice.voice_engine.SARVAM_API_KEY", "test-key"), \
             patch("engines.voice.voice_engine.AZURE_SPEECH_KEY", "test-key"), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=mock_post):
            result = await transcribe(audio, lang="te")
        assert result.engine == "azure"

    @pytest.mark.asyncio
    async def test_all_fail_returns_empty(self):
        """When all STT tiers fail, return STTResult with empty transcript."""
        from engines.voice.voice_engine import transcribe
        audio = make_pcm_wav()

        with patch("engines.voice.voice_engine.SARVAM_API_KEY", ""), \
             patch("engines.voice.voice_engine.AZURE_SPEECH_KEY", ""), \
             patch("engines.voice.voice_engine.HF_API_TOKEN", ""):
            result = await transcribe(audio, lang="te")
        assert result.transcript == ""
        assert result.engine == "none"
        assert result.confidence == 0.0

    @pytest.mark.asyncio
    async def test_whisper_called_with_language_param(self):
        """V15 fix: Whisper must be called with explicit language param."""
        from engines.voice.voice_engine import transcribe
        audio = make_pcm_wav()

        whisper_resp = MagicMock()
        whisper_resp.raise_for_status = MagicMock()
        whisper_resp.json.return_value = {"text": "నా పంటకు నీరు కావాలి"}

        captured = {}
        async def mock_post(url, **kwargs):
            captured["url"] = url
            captured["json"] = kwargs.get("json", {})
            return whisper_resp

        with patch("engines.voice.voice_engine.SARVAM_API_KEY", ""), \
             patch("engines.voice.voice_engine.AZURE_SPEECH_KEY", ""), \
             patch("engines.voice.voice_engine.HF_API_TOKEN", "test-hf"), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=mock_post):
            result = await transcribe(audio, lang="te")

        # V15 fix verification: language param must be in Whisper call
        assert "parameters" in captured["json"], "Whisper call must have parameters key"
        assert captured["json"]["parameters"].get("language") == "te", \
            "Whisper must be called with explicit language='te' (V14 was missing this)"
        assert captured["json"]["parameters"].get("task") == "transcribe"


# ── Recording fetch retry ─────────────────────────────────────────────────────

class TestRecordingFetchRetry:

    @pytest.mark.asyncio
    async def test_retry_on_404_then_success(self):
        """Should retry when Exotel returns 404 (recording not yet available)."""
        from engines.callbot.callbot_engine import _fetch_recording_with_retry
        import httpx

        attempt = {"n": 0}
        async def mock_get(url, **kwargs):
            attempt["n"] += 1
            if attempt["n"] < 3:
                # Simulate Exotel 404 (recording not transcoded yet)
                resp = MagicMock()
                resp.status_code = 404
                resp.content = b""
                return resp
            # Success on 3rd attempt
            resp = MagicMock()
            resp.status_code = 200
            resp.content = make_pcm_wav()  # >1000 bytes
            resp.headers = {"content-type": "audio/wav"}
            return resp

        mock_client = MagicMock()
        mock_client.get = AsyncMock(side_effect=mock_get)

        with patch("asyncio.sleep", new_callable=AsyncMock):  # skip actual waits
            audio_bytes, ct = await _fetch_recording_with_retry(
                "https://example.com/rec.wav", "key", "secret", mock_client, max_attempts=5
            )

        assert len(audio_bytes) > 0, "Should succeed after retries"
        assert attempt["n"] == 3, "Should have retried 3 times"

    @pytest.mark.asyncio
    async def test_all_retries_exhausted_returns_empty(self):
        """Should return empty bytes when all retries fail."""
        from engines.callbot.callbot_engine import _fetch_recording_with_retry

        resp = MagicMock()
        resp.status_code = 404; resp.content = b""
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=resp)

        with patch("asyncio.sleep", new_callable=AsyncMock):
            audio_bytes, ct = await _fetch_recording_with_retry(
                "https://example.com/rec.wav", "key", "secret", mock_client, max_attempts=3
            )

        assert audio_bytes == b""


# ── disease_service ───────────────────────────────────────────────────────────

class TestDiseaseService:

    def test_known_disease_lookup(self):
        from backend.app.services.disease_service import disease_service
        result = disease_service.get_remedy("Early Blight", lang="english")
        assert result["disease"] == "Early Blight"
        assert "copper" in result["advice_text"].lower() or "mancozeb" in result["advice_text"].lower()
        assert result["risk_level"] == "High"

    def test_telugu_remedy_returned(self):
        from backend.app.services.disease_service import disease_service
        result = disease_service.get_remedy("Blast", lang="telugu")
        assert "telugu" in result or len(result["advice_text"]) > 0
        # Should contain Telugu characters
        assert any('\u0c00' <= ch <= '\u0c7f' for ch in result["advice_text"])

    def test_unknown_disease_returns_fallback(self):
        from backend.app.services.disease_service import disease_service
        result = disease_service.get_remedy("XYZ_nonexistent_disease_123")
        assert result["disease"] == "Unknown"

    def test_get_by_crop(self):
        from backend.app.services.disease_service import disease_service
        rice_diseases = disease_service.get_by_crop("Rice")
        assert "Blast" in rice_diseases
        assert "Bacterial Leaf Blight" in rice_diseases

    def test_get_by_symptom(self):
        from backend.app.services.disease_service import disease_service
        result = disease_service.get_by_symptom("yellowing")
        assert result == "Yellowing"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
