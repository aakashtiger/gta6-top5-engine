"""yt-dlp integration shared by discovery, traction refresh and downloading."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import imageio_ffmpeg

from workspace import ROOT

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
            'socket_timeout':15,'retries':0,'extractor_retries':0,'fragment_retries':1,
            'ffmpeg_location':str(folder),'playlistend':1,'concurrent_fragment_downloads':2}
    node=shutil.which('node')
    if node:result['js_runtimes']={'node':{'path':node}}
    return result

def metadata(url):
    import yt_dlp
    with yt_dlp.YoutubeDL({**options(),'skip_download':True}) as loader:
        info=loader.extract_info(url,download=False)
    return {k:info.get(k) for k in ('id','title','description','timestamp','release_timestamp','upload_date','duration','license','view_count','like_count','comment_count','uploader','channel','channel_id','width','height')}

def download(url,folder):
    import yt_dlp
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    settings={**options(),'format':'bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/best[height<=1440]',
              'merge_output_format':'mp4','outtmpl':str(folder/'source-av.%(ext)s'),'max_filesize':300*1024*1024,'overwrites':True}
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

def bounded(action,url,folder=None):
    args=[sys.executable,str(Path(__file__).resolve()),action,url]
    if folder is not None:args.append(str(folder))
    try:
        result=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',
                              timeout=75 if action=='metadata' else 240,creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Public media request timed out; retry later') from None
    try:payload=json.loads(result.stdout)
    except ValueError:raise RuntimeError('Media extractor did not return a valid result') from None
    if not payload.get('ok'):raise RuntimeError(payload.get('error','Public media request failed'))
    return payload['result']

if __name__=='__main__':
    try:
        result=metadata(sys.argv[2]) if sys.argv[1]=='metadata' else download(sys.argv[2],sys.argv[3])
        print(json.dumps({'ok':True,'result':result}),flush=True)
    except Exception as exc:
        # Avoid persisting signed CDN links or headers in logs.
        import re
        error=re.sub(r'https?://\S+','[URL]',str(exc))[:400]
        print(json.dumps({'ok':False,'error':error}),flush=True)
