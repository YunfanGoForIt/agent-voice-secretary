from __future__ import annotations

import base64
import io
import os
import platform
import re
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .config import Config
from .http import ApiError, post_audio, post_json
from .media import MediaController
from .text import speech_chunks, speech_text


@dataclass
class SpeechResult:
    provider: str
    model: str
    chars: int
    fallback_used: bool = False
    error: str = ""
    cancelled: bool = False


class Speaker:
    def __init__(self, config: Config):
        self.config = config
        self.media = MediaController(config)
        self.speech_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.active = False
        self.cancel_requested = False
        self.process_lock = threading.Lock()
        self.processes = set()
        self._system_voice = None

    def speak(self, value: str) -> SpeechResult:
        with self.speech_lock:
            with self.state_lock:
                self.active = True
                self.cancel_requested = False
            try:
                return self.speak_locked(value)
            except (ApiError, OSError, subprocess.SubprocessError):
                if self.cancellation_requested():
                    return self.cancelled_result(value)
                raise
            finally:
                with self.state_lock:
                    self.active = False

    def cancellation_requested(self) -> bool:
        with self.state_lock:
            return self.cancel_requested

    def cancelled_result(self, value: str) -> SpeechResult:
        provider = self.config.tts_provider
        return SpeechResult(
            provider=provider,
            model=self.model_name(provider),
            chars=len(speech_text(value)),
            cancelled=True,
        )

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
            chunks = speech_chunks(text, self.chunk_limit(provider))
            handle = None
            current_chunk = 0
            playback_started = False
            try:
                prepared = []
                for chunk in chunks:
                    if self.cancellation_requested():
                        return self.cancelled_result(text)
                    prepared.append(self.synthesize(provider, chunk))
                if self.cancellation_requested():
                    return self.cancelled_result(text)
                handle = self.media.pause()
                if self.cancellation_requested():
                    return self.cancelled_result(text)
                for index, (audio, extension) in enumerate(prepared):
                    if self.cancellation_requested():
                        return self.cancelled_result(text)
                    current_chunk = index
                    playback_started = True
                    self.play(audio, extension)
                if self.cancellation_requested():
                    return self.cancelled_result(text)
                return SpeechResult(provider=provider, model=model, chars=len(text))
            finally:
                self.media.resume(handle)
        except (ApiError, OSError, subprocess.SubprocessError, ValueError) as error:
            if self.cancellation_requested():
                return self.cancelled_result(text)
            code = error.code if isinstance(error, ApiError) else type(error).__name__
            if self.config.tts_fallback_system:
                handle = None
                try:
                    remaining = chunks[current_chunk:] if playback_started else chunks
                    handle = self.media.pause()
                    self.system_say("。".join(remaining))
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

    def stop(self) -> bool:
        with self.state_lock:
            if not self.active:
                return False
            self.cancel_requested = True
        with self.process_lock:
            processes = list(self.processes)
        for process in processes:
            self.terminate(process)
        self.media.stop()
        return True

    def status(self) -> Dict[str, bool]:
        with self.state_lock:
            active = self.active
            cancelling = active and self.cancel_requested
        with self.process_lock:
            playing = any(process.poll() is None for process in self.processes)
        return {"active": active, "playing": playing, "cancelling": cancelling}

    def close(self) -> None:
        self.stop()
        with self.process_lock:
            processes = list(self.processes)
        for process in processes:
            self.terminate(process)
        self.media.stop()

    def model_name(self, provider: str) -> str:
        if provider == "stepfun":
            return self.config.stepfun_tts_model
        if provider == "minimax":
            return self.config.minimax_tts_model
        if provider == "openai":
            return self.config.openai_tts_model
        if provider == "mimo":
            return self.config.mimo_tts_model
        return self.config.system_voice or ("macOS" if platform.system() == "Darwin" else "System.Speech")

    def chunk_limit(self, provider: str) -> int:
        if provider == "stepfun":
            return 1000
        if provider == "mimo":
            return 500
        return 4000

    def synthesize(self, provider: str, text: str) -> Tuple[bytes, str]:
        if provider == "stepfun":
            return self.stepfun(text)
        if provider == "minimax":
            return self.minimax(text)
        if provider == "openai":
            return self.openai(text)
        if provider == "mimo":
            return self.mimo(text)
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

    def mimo(self, text: str) -> Tuple[bytes, str]:
        base = self.config.mimo_tts_api_base
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        model = self.config.mimo_tts_model
        instruction = self.config.mimo_tts_instruction.strip() or "自然、清晰、平稳的中文播报语气。"
        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "user", "content": instruction},
                {"role": "assistant", "content": text},
            ],
            "audio": {"format": "wav"},
        }
        voice = self.config.mimo_tts_voice.strip()
        if not model.endswith("voicedesign") and voice:
            payload["audio"]["voice"] = self.mimo_voice_value(voice)
        response = post_json(
            url,
            payload,
            self.config.mimo_api_key,
            self.config.tts_timeout,
            max_bytes=50 * 1024 * 1024,
            extra_headers={"api-key": self.config.mimo_api_key},
        )
        choices = response.get("choices") or []
        message = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
        encoded = str((message.get("audio") or {}).get("data") or "")
        if not encoded:
            raise ApiError("empty_audio")
        try:
            audio = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise ApiError("invalid_base64_audio") from None
        return self.validate_audio(audio, {"Content-Type": "audio/wav"}, "wav")

    @staticmethod
    def mimo_voice_value(voice: str) -> str:
        if voice.startswith("data:") or voice.lower().endswith((".mp3", ".wav")) or "/" in voice:
            path = Path(voice).expanduser()
            if path.is_file() and path.stat().st_size <= 10 * 1024 * 1024:
                mime = "audio/wav" if path.suffix.lower() == ".wav" else "audio/mpeg"
                encoded = base64.b64encode(path.read_bytes()).decode("ascii")
                return f"data:{mime};base64,{encoded}"
        return voice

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

    def playback_timeout(self, audio: bytes, extension: str) -> float:
        if extension == "wav":
            try:
                with wave.open(io.BytesIO(audio), "rb") as stream:
                    duration = stream.getnframes() / float(stream.getframerate())
                return min(7200.0, max(30.0, duration * 2.0 + 20.0))
            except (wave.Error, EOFError, ZeroDivisionError):
                raise ApiError("invalid_audio_format") from None
        return max(1800.0, self.config.tts_timeout)

    def terminate(self, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass

    def run_process(self, command: List[str], timeout: float, **options: Any) -> None:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,
        )
        with self.process_lock:
            self.processes.add(process)
        try:
            returncode = process.wait(timeout=timeout)
            if returncode != 0:
                raise subprocess.CalledProcessError(returncode, command)
        except subprocess.TimeoutExpired:
            self.terminate(process)
            raise
        finally:
            with self.process_lock:
                self.processes.discard(process)

    def play(self, audio: bytes, extension: str) -> None:
        path = ""
        try:
            with tempfile.NamedTemporaryFile(prefix="agent-secretary-", suffix="." + extension, delete=False) as handle:
                handle.write(audio)
                path = handle.name
            system = platform.system()
            if system == "Darwin":
                command = ["/usr/bin/afplay", path]
                self.run_process(command, self.playback_timeout(audio, extension))
            elif system == "Windows":
                self.windows_play(path, extension, self.playback_timeout(audio, extension))
            else:
                raise ApiError("audio_playback_unsupported_platform")
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def windows_play(self, path: str, extension: str, timeout: float) -> None:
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
        self.run_process(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            timeout,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def resolve_system_voice(self) -> str:
        if self.config.system_voice:
            return self.config.system_voice
        if self._system_voice is not None:
            return self._system_voice
        self._system_voice = ""
        if platform.system() == "Darwin":
            try:
                result = subprocess.run(
                    ["/usr/bin/say", "-v", "?"],
                    capture_output=True, text=True, timeout=8, check=False,
                )
                voices = []
                for line in result.stdout.splitlines():
                    match = re.match(r"^(.+?)\s{2,}(zh_(?:CN|TW|HK))\b", line)
                    if match:
                        voices.append((match.group(1).strip(), match.group(2)))
                preferred = ("Tingting", "Meijia", "Sinji")
                for name in preferred:
                    if any(voice[0] == name for voice in voices):
                        self._system_voice = name
                        break
                if not self._system_voice and voices:
                    self._system_voice = voices[0][0]
            except (OSError, subprocess.SubprocessError):
                pass
        return self._system_voice

    def system_say(self, text: str) -> None:
        timeout = min(7200.0, max(self.config.tts_timeout, len(text) * 1.5 + 30.0))
        system = platform.system()
        if system == "Darwin":
            command = ["/usr/bin/say"]
            voice = self.resolve_system_voice()
            if voice:
                command.extend(["-v", voice])
            command.append(text)
            self.run_process(command, timeout)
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
} else {
    $chinese = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1
    if ($chinese) { $synth.SelectVoice($chinese.VoiceInfo.Name) }
}
$synth.Speak($env:SECRETARY_SPEECH_TEXT)
$synth.Dispose()
"""
        self.run_process(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            timeout,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
