from workspace import ROOT
"""Generate footage-led Hyperframes projects with phrase captions and local audio."""
import os
from pathlib import Path
import subprocess

import imageio_ffmpeg

def run(args, cwd=None, timeout=1800):
    env = dict(os.environ, HYPERFRAMES_NO_UPDATE_CHECK='1', HYPERFRAMES_TELEMETRY_DISABLED='1')
    root = ROOT
    # Keep large render intermediates on the project drive, not the system disk.
    render_temp = root/'.render-temp'
    render_temp.mkdir(exist_ok=True)
    env.update(TEMP=str(render_temp), TMP=str(render_temp),
               HYPERFRAMES_CACHE_DIR=str(root/'.hyperframes-cache'),
               HYPERFRAMES_EXTRACT_CACHE_DIR='off')
    ffmpeg = Path(imageio_ffmpeg.get_ffmpeg_exe())
    env['HYPERFRAMES_FFMPEG_PATH'] = str(ffmpeg)
    env['HYPERFRAMES_FFPROBE_PATH'] = str(ROOT/'node_modules'/'ffprobe-static'/'bin'/'win32'/'x64'/'ffprobe.exe')
    result = subprocess.run([str(x) for x in args], cwd=cwd, env=env, capture_output=True,
                            text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stdout[-2500:] + '\n' + result.stderr[-2500:])
    return result.stdout

def preview(root, folder, log=print):
    """Render a cheap draft cut for framing/timing review before the final pass.

    The draft is the same composition and resolution, encoded at draft quality.
    It must never be reviewed, recorded or published as the final export.
    """
    cli = root/'node_modules'/'.bin'/'hyperframes.cmd'
    log('Checking Hyperframes project for preview')
    output = run([cli, 'check', '--json', str(folder)])
    (folder/'preview-check.log').write_text(output, encoding='utf-8')
    log('Rendering draft preview')
    video = folder/'preview.mp4'
    output = run([cli, 'render', str(folder), '--quality', 'draft',
                  '--workers', '1', '-o', str(video)])
    (folder/'preview-render.log').write_text(output, encoding='utf-8')
    if not video.exists() or video.stat().st_size < 1000:
        raise ValueError('Preview render did not produce a usable video')
    run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error', '-ss', '1',
         '-i', video, '-frames:v', '1', folder/'preview.jpg'])
    log('Draft preview ready: ' + str(video))
    return video

def render(root, folder, log=print):
    cli = root/'node_modules'/'.bin'/'hyperframes.cmd'
    log('Checking Hyperframes project')
    output = run([cli, 'check', '--json', str(folder)])
    (folder/'check.log').write_text(output, encoding='utf-8')
    log('Rendering Hyperframes MP4')
    output = run([cli, 'render', str(folder), '--quality', 'looks', '--workers', '1', '-o', str(folder/'short.mp4')])
    (folder/'render.log').write_text(output, encoding='utf-8')
    video = folder/'short.mp4'
    if not video.exists() or video.stat().st_size < 1000:
        raise ValueError('Render did not produce a usable video')
    # The browser combines independent tracks. Limit the combined export,
    # preserving its video bit-for-bit, so overlaps cannot clip the AAC master.
    mastered=folder/'short-master.mp4'
    run([imageio_ffmpeg.get_ffmpeg_exe(),'-y','-v','error','-i',video,'-c:v','copy',
         '-af','alimiter=limit=0.72:attack=3:release=80:level=0:latency=1,volume=0.8',
         '-c:a','aac','-b:a','192k','-movflags','+faststart',mastered])
    mastered.replace(video)
    run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-i', video, '-f', 'null', '-'])
    run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error', '-ss', '1', '-i', video, '-frames:v', '1', folder/'preview.jpg'])
    log('Export verified: ' + str(video))
    return video
