import unittest
import wave
from unittest.mock import Mock, patch

import numpy as np

from ai.voice.voice_input import VoiceInput


class VoiceEndpointTests(unittest.TestCase):
    def test_pause_resets_after_more_speech(self):
        voice = VoiceInput(Mock(), Mock(), Mock())
        for setting, blocks in [({}, 8), ({"MAX_VOICE_SILENCE_MS": "1200"}, 15)]:
            with self.subTest(setting=setting), patch.dict("os.environ", setting, clear=True):
                levels = [900] + [0] * 7 + [900] + [0] * blocks
                stream = Mock()
                stream.read.side_effect = [(np.full(1280, level, np.int16), False)
                                           for level in levels]
                path = voice._record_utterance(stream, np)
                self.addCleanup(path.unlink, missing_ok=True)
                with wave.open(str(path)) as audio:
                    self.assertEqual(audio.getnframes(), len(levels) * 1280)
