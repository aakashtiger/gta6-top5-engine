"""The hard gate for a visible, dramatic happening.

The old payoff audit accepted any motion, so a kerb wedge, an empty wide shot and
a death screen could pass. These tests pin the replacement contract: a clip must
declare a named onset/action/consequence, and decoded frames must support it.
Mean brightness is deliberately not a veto because GTA 6 has real night scenes;
contrast and the mostly-black test still stop death screens and black frames.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import imageio_ffmpeg
import happening


def synthetic_event(folder, seconds=2.2, low=48, span=160):
    """A textured yard with a white box that slides and then stops.

    `low`/`span` set the background band so a test can build a genuine night
    scene whose mean brightness is below the old luminance floor.
    """
    folder = Path(folder)
    height, width = 360, 640
    yy, xx = np.mgrid[0:height, 0:width]
    background = ((xx * 3 + yy * 5) % span + low).astype('uint8')
    Image.fromarray(background).convert('RGB').save(folder / 'background.png')
    Image.new('RGB', (120, 120), 'white').save(folder / 'box.png')
    clip = folder / 'event.mp4'
    position = "if(lt(t,0.5),200,if(lt(t,1.1),200+160*(t-0.5)/0.6,360))"
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error',
        '-loop', '1', '-i', str(folder / 'background.png'),
        '-loop', '1', '-i', str(folder / 'box.png'),
        '-filter_complex', f"[0:v][1:v]overlay=x='{position}':y=120",
        '-t', str(seconds), '-r', '12', '-pix_fmt', 'yuv420p', str(clip)], check=True)
    return clip, width, height


def moment(**changes):
    row = {
        'rank': 1,
        'name': 'Synthetic launch',
        'source': 'synthetic',
        'event_key': 'synthetic-launch',
        'cuts': [[0.0, 2.2]],
        'start': 0.0,
        'end': 2.2,
        'payoff_window': [0.6, 1.6],
        'happening': {
            'type': 'launch',
            'onset': 0.55,
            'action': 0.9,
            'consequence': 1.5,
            'before': 'the white box sits on the left',
            'after': 'the white box rests on the right',
            'observation': 'A white box slides across the textured background.',
        },
        'payoff_observation': 'A white box slides across the textured background and stops on the right.',
    }
    row.update(changes)
    return row


class DeclarationTest(unittest.TestCase):
    """These fail before decoding, so they need no video."""

    def test_undeclared_happening_is_refused(self):
        row = moment()
        row.pop('happening')
        with self.assertRaisesRegex(ValueError, 'Declare moment.happening'):
            happening.audit(row, {'id': 'synthetic', 'file': 'missing.mp4',
                                  'width': 640, 'height': 360})

    def test_wedge_is_not_a_crazy_happening(self):
        row = moment()
        row['happening']['type'] = 'wedge'
        with self.assertRaisesRegex(ValueError, 'not a crazy happening'):
            happening.audit(row, {'id': 'synthetic', 'file': 'missing.mp4',
                                  'width': 640, 'height': 360})

    def test_action_outside_the_payoff_window_is_refused(self):
        row = moment()
        row['payoff_window'] = [0.2, 0.5]
        with self.assertRaisesRegex(ValueError, 'outside the payoff window'):
            happening.audit(row, {'id': 'synthetic', 'file': 'missing.mp4',
                                  'width': 640, 'height': 360})

    def test_before_and_after_must_describe_different_states(self):
        row = moment()
        row['happening']['after'] = row['happening']['before']
        with self.assertRaisesRegex(ValueError, 'same state'):
            happening.audit(row, {'id': 'synthetic', 'file': 'missing.mp4',
                                  'width': 640, 'height': 360})

    def test_a_clip_that_ends_on_the_action_is_refused(self):
        row = moment()
        row['happening']['consequence'] = 2.15
        with self.assertRaisesRegex(ValueError, 'remains after the consequence'):
            happening.audit(row, {'id': 'synthetic', 'file': 'missing.mp4',
                                  'width': 640, 'height': 360})


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.clip, width, height = synthetic_event(self.folder.name)
        self.source = {'id': 'synthetic', 'file': str(self.clip),
                       'width': width, 'height': height,
                       'url': 'https://example.com/synthetic',
                       'sha256': '0' * 64}

    def tearDown(self):
        self.folder.cleanup()

    def test_a_declared_visible_happening_passes(self):
        report = happening.audit(moment(), self.source)
        self.assertTrue(report['passed'])
        self.assertEqual(report['type'], 'launch')
        self.assertGreater(report['action_share'], 0.3)
        self.assertGreater(report['state_change'], 4)
        self.assertGreater(report['action_luminance'], 38)

    def test_a_dark_night_clip_is_not_refused_for_brightness(self):
        # GTA 6 has real night scenes, so mean brightness is not a veto. This
        # clip is dark enough to fail the retired 38 luminance floor; the
        # mostly-black rule is pinned by its own test below, so it is relaxed
        # here to isolate brightness.
        with tempfile.TemporaryDirectory() as night:
            clip, width, height = synthetic_event(night, low=12, span=20)
            source = {**self.source, 'file': str(clip), 'width': width, 'height': height}
            report = happening.audit(moment(), source, {'max_dark_fraction': 0.98})
        self.assertLess(report['action_luminance'], 38)
        self.assertTrue(report['passed'])

    def test_a_mostly_black_frame_is_refused(self):
        with tempfile.TemporaryDirectory() as black:
            clip, width, height = synthetic_event(black, low=0, span=24)
            source = {**self.source, 'file': str(clip), 'width': width, 'height': height}
            with self.assertRaisesRegex(ValueError, 'mostly black'):
                happening.audit(moment(), source)

    def test_recorded_user_permission_keeps_a_dark_scene(self):
        # GTA 6 plays at night and the user asked for the dark warehouse beats.
        # The exception is recorded, not a silent threshold change, and every
        # motion/state/crop rule still runs.
        with tempfile.TemporaryDirectory() as black:
            clip, width, height = synthetic_event(black, low=0, span=24)
            source = {**self.source, 'file': str(clip), 'width': width, 'height': height}
            granted = moment(dark_scene={'requested_by': 'user',
                                         'instruction': 'night dark shots can be kept'})
            report = happening.audit(granted, source)
        self.assertTrue(report['passed'])
        self.assertTrue(report['dark_scene'])
        self.assertEqual(report['dark_scene_instruction'], 'night dark shots can be kept')

    def test_permission_needs_the_users_instruction(self):
        with tempfile.TemporaryDirectory() as black:
            clip, width, height = synthetic_event(black, low=0, span=24)
            source = {**self.source, 'file': str(clip), 'width': width, 'height': height}
            for value in ({'requested_by': 'user', 'instruction': ''},
                          {'requested_by': 'agent', 'instruction': 'I decided'}):
                with self.assertRaisesRegex(ValueError, 'mostly black'):
                    happening.audit(moment(dark_scene=value), source)

    def test_permission_cannot_keep_an_empty_black_frame(self):
        # A permission is not a licence to ship a black screen: the floor still
        # refuses a frame with no visible content at all.
        with tempfile.TemporaryDirectory() as void:
            clip = Path(void) / 'black.mp4'
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error',
                            '-f', 'lavfi', '-i', 'color=c=0x020202:s=640x360:d=2.2:r=12',
                            '-pix_fmt', 'yuv420p', str(clip)], check=True)
            source = {**self.source, 'file': str(clip)}
            granted = moment(dark_scene={'requested_by': 'user', 'instruction': 'keep dark shots'})
            with self.assertRaisesRegex(ValueError, 'effectively black|local object change'):
                happening.audit(granted, source)

    def test_a_flat_frame_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'too flat'):
            happening.audit(moment(), self.source, {'min_contrast': 250})

    def test_a_global_camera_move_is_not_a_local_happening(self):
        with self.assertRaisesRegex(ValueError, 'local object change'):
            happening.audit(moment(), self.source, {'max_active_fraction': 0.0})


if __name__ == '__main__':
    unittest.main()
