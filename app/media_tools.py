"""yt-dlp integration shared by discovery, traction refresh and downloading."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import imageio_ffmpeg

from workspace import ROOT

# One policy for every production fetch: a window is bounded, and a whole file is
# only acceptable for something short. Review copies are low resolution and are
# made by scan.py, which is a different function with its own ceiling.
MAX_WHOLE_SECONDS = 1800
MAX_SECTION_SECONDS = 300


def guard_window(seconds, start=None, end=None):
    """Refuse the two download shapes that starve or bloat the pool."""
    if start is not None and end is not None:
        if not 0 <= float(start) < float(end):
            raise ValueError('Section must be a real start<end window')
        if float(end) - float(start) > MAX_SECTION_SECONDS + 0.1:
            raise ValueError(f'A section may be at most {MAX_SECTION_SECONDS} seconds; '
                             'inspect a narrower window')
        return
    if seconds and float(seconds) > MAX_WHOLE_SECONDS:
        raise ValueError(f'Source is {float(seconds) / 60:.0f} minutes long; fetch a window '
                         f'with --section START-END (max {MAX_SECTION_SECONDS}s) instead of '
                         'the whole file')


def parse_section(value):
    """'7200-7380' -> (7200.0, 7380.0); anything else is a user error."""
    if not value:
        return None, None
    text = str(value).strip()
    if '-' not in text:
        raise ValueError('Section must be START-END in seconds, for example 7200-7380')
    start, end = text.split('-', 1)
    return float(start), float(end)

class QuietLogger:
    def debug(self,*args):pass
    def info(self,*args):pass
    def warning(self,*args):pass
    def error(self,*args):pass

def options():
    folder=ROOT/'runtime-bin';folder.mkdir(exist_ok=True)
    binaries={'ffmpeg.exe':Path(imageio_ffmpeg.get_ffmpeg_exe()),
              'ffprobe.exe':ROOT/'node_modules'/'ffprobe-static'/'bin'/'win32'/'x64'/'ffprobe.exe'}
    for name,path in binaries.items():
        if path.exists() and not (folder/name).exists():shutil.copy2(path,folder/name)
    result={'quiet':True,'logger':QuietLogger(),'no_warnings':True,'noprogress':True,'noplaylist':True,
            'socket_timeout':20,'retries':2,'extractor_retries':1,'fragment_retries':5,
            'ffmpeg_location':str(folder),'playlistend':1,'concurrent_fragment_downloads':2,
            # This host's IPv6 route gets YouTube's "confirm you're not a bot"
            # challenge for every player client, while IPv4 answers normally.
            # Bind outbound sockets to 0.0.0.0 so requests use IPv4.
            'source_address':'0.0.0.0'}
    node=shutil.which('node')
    if node:result['js_runtimes']={'node':{'path':node}}
    return result

def metadata(url):
    import yt_dlp
    with yt_dlp.YoutubeDL({**options(),'skip_download':True}) as loader:
        info=loader.extract_info(url,download=False)
    return {k:info.get(k) for k in ('id','title','description','timestamp','release_timestamp','upload_date','duration','license','view_count','like_count','comment_count','uploader','channel','channel_id','width','height')}

def download(url,folder,start=None,end=None):
    import yt_dlp
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    settings={**options(),
              # House rule: 1080p is the ceiling, even for a 4K upload. A 20-minute
              # 4K file is over 1.5 GB and buys nothing, because every delivered
              # clip is at most 60 seconds and is re-encoded anyway.
              'format':('bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/'
                        'best[height<=1080]'),
              'merge_output_format':'mp4','outtmpl':str(folder/'source-av.%(ext)s'),'max_filesize':900*1024*1024,'overwrites':True}
    if start is not None and end is not None:
        # yt-dlp's partial-download check calls FFmpegFD.available() with no
        # explicit path, so it looks at PATH and ignores ffmpeg_location. Put the
        # bundled binaries on PATH for this process.
        import os
        os.environ['PATH'] = str(ROOT / 'runtime-bin') + os.pathsep + os.environ.get('PATH', '')
        # A multi-hour stream is not downloaded whole: fetch only the window that
        # will be inspected, and record the offset so the source stays traceable.
        settings['download_ranges']=lambda info,ctx:[{'start_time':float(start),
                                                     'end_time':float(end)}]
        settings['force_keyframes_at_cuts']=True
        settings['max_filesize']=None
    with yt_dlp.YoutubeDL(settings) as loader:
        info=loader.extract_info(url,download=True)
        file=Path(loader.prepare_filename(info))
        if not file.exists() and file.with_suffix('.mp4').exists():file=file.with_suffix('.mp4')
    if not file.exists():raise ValueError('No media file was produced')
    probe=subprocess.run([str(ROOT/'runtime-bin'/'ffprobe.exe'),'-v','error','-show_entries','stream=codec_type,width,height:format=duration','-of','json',str(file)],capture_output=True,text=True,timeout=30,check=True)
    data=json.loads(probe.stdout)
    video=next((s for s in data.get('streams',[]) if s.get('codec_type')=='video'),None)
    if not video:raise ValueError('Downloaded file has no video track')
    if min(video.get('width',0),video.get('height',0))<360:
        raise ValueError('Only a low-resolution video was returned; refusing to mark it production-ready')
    return {'file':str(file),'width':video['width'],'height':video['height'],'duration':float(data['format']['duration']),
            'has_audio':any(s.get('codec_type')=='audio' for s in data['streams'])}

def bounded(action,url,folder=None,start=None,end=None):
    args=[sys.executable,str(Path(__file__).resolve()),action,url]
    if folder is not None:args.append(str(folder))
    if start is not None and end is not None:args+= [str(start),str(end)]
    try:
        result=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',
                              timeout=75 if action=='metadata' else 900,creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Public media request timed out; retry later') from None
    try:payload=json.loads(result.stdout)
    except ValueError:raise RuntimeError('Media extractor did not return a valid result') from None
    if not payload.get('ok'):raise RuntimeError(payload.get('error','Public media request failed'))
    return payload['result']

if __name__=='__main__':
    try:
        if sys.argv[1]=='metadata':
            result=metadata(sys.argv[2])
        elif len(sys.argv)>4:
            result=download(sys.argv[2],sys.argv[3],float(sys.argv[4]),float(sys.argv[5]))
        else:
            result=download(sys.argv[2],sys.argv[3])
        print(json.dumps({'ok':True,'result':result}),flush=True)
    except Exception as exc:
        # Avoid persisting signed CDN links or headers in logs.
        import re
        error=re.sub(r'https?://\S+','[URL]',str(exc))[:400]
        print(json.dumps({'ok':False,'error':error}),flush=True)
