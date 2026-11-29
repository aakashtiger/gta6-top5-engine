import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import imageio_ffmpeg

import framing


class FramingTest(unittest.TestCase):
    def test_cover_crop_width_uses_the_full_height(self):
        self.assertAlmostEqual(framing.cover_width(1920, 1080, 1080, 1920), 607.5, places=1)
        self.assertEqual(framing.cover_width(1080, 1920, 1080, 1920), 1080.0)

    def test_centre_maps_to_fifty_percent(self):
        self.assertEqual(framing.focus_percent(960, 1920, 1080, 1080, 1920), 50.0)

    def test_action_at_the_edge_moves_the_crop(self):
        self.assertEqual(framing.focus_percent(0, 1920, 1080, 1080, 1920), 0.0)
        self.assertEqual(framing.focus_percent(1920, 1920, 1080, 1080, 1920), 100.0)

    def test_motion_on_the_right_centres_the_crop_there(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / 'moving.mp4'
            subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error',
                '-f', 'lavfi', '-i', 'color=c=black:s=640x360:d=2:r=12',
                '-f', 'lavfi', '-i', 'color=c=white:s=70x70:d=2:r=12',
                '-filter_complex', "[0][1]overlay=x='500+20*sin(2*PI*t)':y=150",
                '-pix_fmt', 'yuv420p', str(clip)], check=True)
            found = framing.action_center(clip, 0, 2, 640, 360)
            self.assertIsNotNone(found)
            self.assertGreater(found['x'], 0.6)
            placed = framing.place(clip, 0, 2, 640, 360, 360, 640)
            self.assertGreater(placed['focus'], 55)

    def test_a_still_frame_has_no_action_centre(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / 'still.mp4'
            subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error',
                '-f', 'lavfi', '-i', 'color=c=black:s=320x180:d=2:r=10',
                '-pix_fmt', 'yuv420p', str(clip)], check=True)
            self.assertIsNone(framing.action_center(clip, 0, 2, 320, 180))


if __name__ == '__main__':
    unittest.main()
