import hashlib
import pytest
from experiments.speaker_ecapa_comparison import decode, digest


def test_digest_uses_audio_bytes(tmp_path):
    audio = tmp_path / 'source.wav'
    audio.write_bytes(b'audio')
    assert digest(audio) == hashlib.sha256(b'audio').hexdigest()


@pytest.mark.parametrize(('start','end'), [(-1., 1.), (1., 1.), (2., 1.), (0., 21.)])
def test_invalid_excerpt_does_not_invoke_ffmpeg(tmp_path, start, end):
    with pytest.raises(ValueError, match='invalid audio range'):
        decode(tmp_path / 'none.wav', start, end)
