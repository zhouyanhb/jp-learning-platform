"""Round 29G: real MP3 normalization and fail-closed PCM input.

The tests deliberately stop at the PCM boundary. They do not claim CTC,
ranking, or full production pipeline acceptance.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np

from jp_learning_platform.domain.models import (
    Document, PipelineContext, Segment, Sentence, Subtitle, TimeRange,
)
from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
    AcousticShadowObserver,
)
from jp_learning_platform.infrastructure.pipeline_cache import FFmpegAudioNormalizer


def make_wav(path: Path, rate: int = 16000, frequency: int = 440) -> None:
    samples = (10000 * np.sin(2 * np.pi * frequency * np.arange(rate) / rate))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.astype("<i2").tobytes())


class TestRound29GPcmInput(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def observer(self, normalizer=None):
        return AcousticShadowObserver(
            report_directory=self.root / "shadow",
            audio_normalizer=normalizer,
            source_module_loader=object(),
            write_audio_previews=False,
        )

    def make_mp3(self, stem="input", frequency=440):
        if not shutil.which("ffmpeg"):
            self.skipTest("FFmpeg required for real MP3 test")
        source_wav = self.root / f"{stem}.wav"
        source = self.root / f"{stem}.mp3"
        # Exercise resampling, not merely reading an already normalized file.
        make_wav(source_wav, rate=44100, frequency=frequency)
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source_wav),
             "-c:a", "libmp3lame", str(source)],
            check=True, capture_output=True,
        )
        return source

    def test_real_mp3_normalized_once_and_matches_smoke_pcm(self):
        source = self.make_mp3()
        original = source.read_bytes()
        normalizer = Mock(wraps=FFmpegAudioNormalizer())
        observer = self.observer(normalizer)

        pcm, error = observer._resolve_pcm_source(source)
        self.assertIsNone(error)
        self.assertIsNotNone(pcm)
        self.assertEqual(observer._resolve_pcm_source(source), (pcm, None))
        self.assertEqual(normalizer.normalize.call_count, 1)
        self.assertEqual(observer.pcm_reader.decode_count, 1)
        evidence = observer.pcm_reader.evidence_for(pcm)
        self.assertEqual((evidence.sample_rate, evidence.channels,
                          evidence.sample_width_bytes), (16000, 1, 2))
        self.assertEqual(evidence.sha256, hashlib.sha256(pcm.read_bytes()).hexdigest())
        self.assertEqual(observer._pcm_input["source_sha256"],
                         hashlib.sha256(original).hexdigest())
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(pcm.is_relative_to(observer.report_directory))

        # Independent comparison with the reviewed Round 29F smoke command.
        expected = self.root / "reference.wav"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source),
             "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
             str(expected)],
            check=True, capture_output=True,
        )
        with wave.open(str(expected), "rb") as ref, wave.open(str(pcm), "rb") as got:
            self.assertEqual(ref.getnframes(), got.getnframes())
            self.assertEqual(ref.readframes(ref.getnframes()),
                             got.readframes(got.getnframes()))
        for start in (0, 1600, 3200):
            window = observer.pcm_reader.window(
                pcm, start_sample=start, end_sample_exclusive=start + 800,
            )
            self.assertEqual(window.global_start_sample, start)
            self.assertEqual(window.duration_samples, 800)
        self.assertEqual(observer.pcm_reader.decode_count, 1)

    def test_default_project_normalizer_if_runner_has_none(self):
        source = self.make_mp3()
        observer = self.observer()
        pcm, error = observer._resolve_pcm_source(source)
        self.assertIsNone(error)
        self.assertIsNotNone(pcm)
        self.assertEqual(observer._pcm_input["normalizer"], "FFmpegAudioNormalizer")
        self.assertEqual(observer._pcm_input["normalization_attempt_count"], 1)
        self.assertEqual(observer.pcm_reader.decode_count, 1)

    def test_wav_preserves_original_path_without_normalizing(self):
        source = self.root / "input.wav"
        make_wav(source)
        normalizer = Mock()
        observer = self.observer(normalizer)
        self.assertEqual(observer._resolve_pcm_source(source), (source, None))
        self.assertEqual(observer._resolve_pcm_source(source), (source, None))
        normalizer.normalize.assert_not_called()
        self.assertEqual(observer.pcm_reader.decode_count, 1)

    def test_multiple_mp3_files_do_not_share_pcm_artifact(self):
        first = self.make_mp3("first", 440)
        second = self.make_mp3("second", 660)
        normalizer = Mock(wraps=FFmpegAudioNormalizer())
        observer = self.observer(normalizer)
        a, error_a = observer._resolve_pcm_source(first)
        b, error_b = observer._resolve_pcm_source(second)
        self.assertIsNone(error_a)
        self.assertIsNone(error_b)
        self.assertNotEqual(a, b)
        self.assertNotEqual(observer.pcm_reader.evidence_for(a).sha256,
                            observer.pcm_reader.evidence_for(b).sha256)
        self.assertEqual(normalizer.normalize.call_count, 2)
        self.assertEqual(observer.pcm_reader.decode_count, 2)

    def test_normalization_failure_is_blocked_once_in_public_observer(self):
        source = self.root / "broken.mp3"
        source.write_bytes(b"invalid mp3")
        normalizer = Mock()
        normalizer.normalize.side_effect = RuntimeError("deliberate failure")
        observer = self.observer(normalizer)
        sentences = tuple(
            Sentence("はい", TimeRange(i, i + 0.5)) for i in range(3)
        )
        document = Document(
            source_path=source,
            segments=(Segment(0, "はいはいはい", TimeRange(0, 3), sentences),),
            subtitles=tuple(
                Subtitle(index=i + 1, text="はい", time_range=s.time_range,
                         source_sentence_index=i, start_char=0, end_char=2)
                for i, s in enumerate(sentences)
            ),
        )
        context = PipelineContext("round29g-test", document, self.root)
        official = self.root / "official.json"
        official.write_bytes(b"unchanged official output")
        with patch.object(AcousticShadowObserver, "_provenance", return_value={}):
            result = observer.observe(
                context=context, source_path=source, execution_path="cached",
            )
        self.assertEqual(result.blocked_count, 3)
        self.assertEqual(len(result.records), 3)
        self.assertEqual(normalizer.normalize.call_count, 1)
        self.assertEqual(result.decode_count, 0)
        self.assertEqual(result.report["pcm_input"]["status"], "BLOCKED")
        for record in result.records:
            self.assertEqual(record["trigger_reason"], "AUDIO_NORMALIZATION_BLOCKED")
            self.assertEqual(record["automatic_action"], "ABSTAIN")
        self.assertEqual(context.document, document)
        self.assertEqual(official.read_bytes(), b"unchanged official output")
        self.assertEqual(source.read_bytes(), b"invalid mp3")

    def test_wrong_sample_rate_blocks_and_does_not_retry(self):
        source = self.root / "fake.mp3"
        source.write_bytes(b"test")
        normalizer = Mock()
        def wrong_format(_source, directory, _digest):
            result = directory / "wrong.wav"
            make_wav(result, rate=8000)
            return result
        normalizer.normalize.side_effect = wrong_format
        observer = self.observer(normalizer)
        first = observer._resolve_pcm_source(source)
        self.assertIsNone(first[0])
        self.assertEqual(first[1][0], "AUDIO_NORMALIZATION_BLOCKED")
        self.assertEqual(observer._resolve_pcm_source(source), first)
        self.assertEqual(normalizer.normalize.call_count, 1)

    def test_missing_input_never_normalizes(self):
        normalizer = Mock()
        observer = self.observer(normalizer)
        result = observer._resolve_pcm_source(self.root / "absent.mp3")
        self.assertEqual(result[1][0], "AUDIO_FILE_UNAVAILABLE")
        normalizer.normalize.assert_not_called()

    def test_unrelated_normalized_path_is_refused(self):
        source = self.root / "input.mp3"
        source.write_bytes(b"test")
        unrelated = self.root / "unrelated.wav"
        make_wav(unrelated)
        normalizer = Mock()
        normalizer.normalize.return_value = unrelated
        observer = self.observer(normalizer)
        self.assertEqual(observer._resolve_pcm_source(source)[1][0],
                         "AUDIO_NORMALIZATION_BLOCKED")
        self.assertEqual(observer.pcm_reader.decode_count, 0)


if __name__ == "__main__":
    unittest.main()
