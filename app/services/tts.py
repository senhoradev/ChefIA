import io
import math
import struct
import wave
from typing import Protocol


class TTSError(RuntimeError):
    pass


class TTSClient(Protocol):
    name: str

    def synthesize(self, text: str) -> bytes:
        """Retorna um arquivo WAV completo."""
        ...


def pcm_to_wav(pcm: bytes, rate: int = 24000, channels: int = 1, sample_width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(sample_width)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


class MockTTSClient:
    """Gera um bipe curto para testar o fluxo de áudio sem chamar a API."""

    name = "mock"

    def synthesize(self, text: str) -> bytes:
        rate = 24000
        seconds = min(3.0, max(1.0, len(text) / 400))
        frames = bytearray()
        for n in range(int(rate * seconds)):
            freq = 523 if (n // (rate // 4)) % 2 == 0 else 659
            sample = int(6000 * math.sin(2 * math.pi * freq * n / rate))
            frames += struct.pack("<h", sample)
        return pcm_to_wav(bytes(frames), rate=rate)


class GeminiTTSClient:
    name = "gemini"

    def __init__(self, api_key: str, model: str, voice: str, timeout_s: float = 60):
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=int(timeout_s * 1000)),
        )
        self._model = model
        self._voice = voice

    def synthesize(self, text: str) -> bytes:
        from google.genai import types

        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=text,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name=self._voice
                            )
                        )
                    ),
                ),
            )
            pcm = response.candidates[0].content.parts[0].inline_data.data
            # O Gemini TTS devolve PCM bruto: 24 kHz, mono, 16 bits.
            return pcm_to_wav(pcm)
        except Exception as exc:
            raise TTSError(f"Falha ao gerar áudio com o Gemini TTS: {exc}") from exc
