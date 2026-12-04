from __future__ import annotations

import os
import platform
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from typing import Any, Dict, Tuple

from .config import Config
from .http import ApiError, post_audio, post_json
from .media import MediaController
from .text import speech_text


@dataclass
class SpeechResult:
    provider: str
    model: str
    chars: int
    fallback_used: bool = False
    error: str = ""


class Speaker:
    def __init__(self, config: Config):
        self.config = config
        self.media = MediaController(config)
        self.speech_lock = threading.Lock()

    def speak(self, value: str) -> SpeechResult:
        with self.speech_lock:
            return self.speak_locked(value)

    def speak_locked(self, value: str) -> SpeechResult:
        text = speech_text(value)
        if not text:
            raise ApiError("empty_speech")
        provider = self.config.tts_provider
        model = self.model_name(provider)
        if provider == "system":
            handle = self.media.pause()
            try:
                self.system_say(text)
                return SpeechResult(provider="system", model=self.model_name("system"), chars=len(text))
            finally:
                self.media.resume(handle)
        try:
            audio, extension = self.synthesize(provider, text)
            handle = self.media.pause()
            try:
                self.play(audio, extension)
                return SpeechResult(provider=provider, model=model, chars=len(text))
            finally:
                self.media.resume(handle)
        except (ApiError, OSError, subprocess.SubprocessError, ValueError) as error:
            code = error.code if isinstance(error, ApiError) else type(error).__name__
            if self.config.tts_fallback_system:
                handle = None
                try:
                    handle = self.media.pause()
                    self.system_say(text)
                    return SpeechResult(
                        provider=provider,
                        model=model,
                        chars=len(text),
                        fallback_used=True,
                        error=f"tts:{code}",
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
                finally:
                    self.media.resume(handle)
            raise ApiError(f"tts:{code}") from None

    def close(self) -> None:
        self.media.stop()

    def model_name(self, provider: str) -> str:
        if provider == "stepfun":
            return self.config.stepfun_tts_model
        if provider == "minimax":
            return self.config.minimax_tts_model
        if provider == "openai":
            return self.config.openai_tts_model
        return self.config.system_voice or ("macOS" if platform.system() == "Darwin" else "System.Speech")

    def synthesize(self, provider: str, text: str) -> Tuple[bytes, str]:
        if provider == "stepfun":
            return self.stepfun(text)
        if provider == "minimax":
            return self.minimax(text)
        if provider == "openai":
            return self.openai(text)
        raise ApiError("unsupported_tts_provider")

    def stepfun(self, text: str) -> Tuple[bytes, str]:
        base = self.config.stepfun_tts_api_base
        path = "/audio/speech" if base.endswith("/step_plan/v1") else "/step_plan/v1/audio/speech"
        payload: Dict[str, Any] = {
            "model": self.config.stepfun_tts_model,
            "input": text,
            "voice": self.config.stepfun_tts_voice,
            "response_format": "wav",
            "speed": 1.0,
            "volume": 1.0,
            "text_normalization": "enhanced",
            "sample_rate": 48000,
        }
        if self.config.stepfun_tts_instruction and self.config.stepfun_tts_model == "stepaudio-2.5-tts":
            payload["instruction"] = self.config.stepfun_tts_instruction
        audio, headers = post_audio(base + path, payload, self.config.stepfun_api_key, self.config.tts_timeout)
        return self.validate_audio(audio, headers, "wav")

    def minimax(self, text: str) -> Tuple[bytes, str]:
        base = self.config.minimax_tts_api_base
        url = base if base.endswith("/t2a_v2") else base + "/t2a_v2"
        voice: Dict[str, Any] = {
            "voice_id": self.config.minimax_tts_voice,
            "speed": 1.0,
            "vol": 1.0,
            "pitch": 0,
        }
        if self.config.minimax_tts_emotion:
            voice["emotion"] = self.config.minimax_tts_emotion
        payload = {
            "model": self.config.minimax_tts_model,
            "text": text,
            "stream": False,
            "language_boost": "auto",
            "voice_setting": voice,
            "audio_setting": {
                "format": "wav",
                "sample_rate": 32000,
                "bitrate": 128000,
                "channel": 1,
            },
        }
        response = post_json(url, payload, self.config.minimax_api_key, self.config.tts_timeout)
        base_response = response.get("base_resp") or {}
        if int(base_response.get("status_code") or 0) != 0:
            raise ApiError(f"minimax_{base_response.get('status_code')}")
        encoded = str((response.get("data") or {}).get("audio") or "")
        if not encoded:
            raise ApiError("empty_audio")
        try:
            audio = bytes.fromhex(encoded)
        except ValueError:
            raise ApiError("invalid_hex_audio") from None
        return self.validate_audio(audio, {"Content-Type": "audio/wav"}, "wav")

    def openai(self, text: str) -> Tuple[bytes, str]:
        payload: Dict[str, Any] = {
            "model": self.config.openai_tts_model,
            "input": text,
            "voice": self.config.openai_tts_voice,
            "response_format": "wav",
            "speed": 1.0,
            "stream_format": "audio",
        }
        if self.config.openai_tts_instruction and self.config.openai_tts_model not in {"tts-1", "tts-1-hd"}:
            payload["instructions"] = self.config.openai_tts_instruction
        audio, headers = post_audio(
            self.config.openai_tts_api_base + "/audio/speech",
            payload,
            self.config.openai_api_key,
            self.config.tts_timeout,
        )
        return self.validate_audio(audio, headers, "wav")

    def validate_audio(self, audio: bytes, headers: Any, extension: str) -> Tuple[bytes, str]:
        if len(audio) < 44:
            raise ApiError("empty_audio")
        content_type = ""
        if hasattr(headers, "get"):
            content_type = str(headers.get("Content-Type") or headers.get("content-type") or "").lower()
        if audio.startswith(b"RIFF") and audio[8:12] == b"WAVE":
            return audio, "wav"
        if audio.startswith(b"ID3") or audio[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"} or "mpeg" in content_type:
            return audio, "mp3"
        raise ApiError("invalid_audio_format")

    def play(self, audio: bytes, extension: str) -> None:
        path = ""
        try:
            with tempfile.NamedTemporaryFile(prefix="agent-secretary-", suffix="." + extension, delete=False) as handle:
                handle.write(audio)
                path = handle.name
            system = platform.system()
            if system == "Darwin":
                command = ["/usr/bin/afplay", path]
                subprocess.run(command, check=True, timeout=self.config.tts_timeout)
            elif system == "Windows":
                self.windows_play(path, extension)
            else:
                raise ApiError("audio_playback_unsupported_platform")
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def windows_play(self, path: str, extension: str) -> None:
        env = os.environ.copy()
        env["SECRETARY_AUDIO_PATH"] = path
        if extension == "wav":
            script = r"""
Add-Type -AssemblyName System
$player = New-Object System.Media.SoundPlayer $env:SECRETARY_AUDIO_PATH
$player.PlaySync()
$player.Dispose()
"""
        else:
            script = r"""
$player = New-Object -ComObject WMPlayer.OCX
$player.URL = $env:SECRETARY_AUDIO_PATH
$player.controls.play()
$deadline = [DateTime]::UtcNow.AddMinutes(30)
while ($player.playState -ne 1 -and [DateTime]::UtcNow -lt $deadline) {
    Start-Sleep -Milliseconds 250
}
$player.controls.stop()
$player.close()
"""
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            check=True,
            timeout=self.config.tts_timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def system_say(self, text: str) -> None:
        system = platform.system()
        if system == "Darwin":
            command = ["/usr/bin/say"]
            if self.config.system_voice:
                command.extend(["-v", self.config.system_voice])
            command.append(text)
            subprocess.run(command, check=True, timeout=self.config.tts_timeout)
            return
        if system != "Windows":
            raise ApiError("system_speech_unsupported_platform")
        env = os.environ.copy()
        env["SECRETARY_SPEECH_TEXT"] = text
        env["SECRETARY_SPEECH_VOICE"] = self.config.system_voice
        script = r"""
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($env:SECRETARY_SPEECH_VOICE) {
    $synth.SelectVoice($env:SECRETARY_SPEECH_VOICE)
}
$synth.Speak($env:SECRETARY_SPEECH_TEXT)
$synth.Dispose()
"""
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            check=True,
            timeout=self.config.tts_timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
