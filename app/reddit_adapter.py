"""Adapter to the user's chosen pinned Reddit scraper and browser exports."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse
from traction import metrics, stamp

from workspace import ROOT
REPOSITORY=ROOT/'vendor'/'reddit-universal-scraper'

def normalize(post,source,observed=None):
    if post.get('over_18') or post.get('is_nsfw') or post.get('spoiler') or post.get('is_spoiler'):return None
    permalink=post.get('permalink','')
    url='https://www.reddit.com'+permalink if permalink.startswith('/') else permalink
    parsed=urlparse(url)
    if parsed.scheme!='https' or parsed.hostname not in ('www.reddit.com','reddit.com','old.reddit.com') or '/comments/' not in parsed.path:
        return None
    # Stable IDs across equivalent Reddit host variants.
    url='https://www.reddit.com'+parsed.path
    raw=post.get('created_utc')
    published=datetime.fromtimestamp(raw,timezone.utc).isoformat() if isinstance(raw,(int,float)) else (stamp(raw).isoformat() if stamp(raw) else None)
    observed=post.get('observed_at') or observed or datetime.now(timezone.utc).isoformat()
    return {'id':hashlib.sha256(url.encode()).hexdigest()[:20],'source_id':source['id'],'platform':'reddit',
            'creator':post.get('author') or source['name'],'official':False,'title':str(post.get('title',''))[:2000],
            'url':url,'published_at':published,'fetched_at':datetime.now(timezone.utc).isoformat(),
            'summary':('r/'+source['subreddit']+' '+str(post.get('selftext','')))[:3000],
            'metrics':metrics(score=post.get('score'),comments=post.get('num_comments'),observed_at=observed,source='Reddit public score/comments'),
            'linked_url':post.get('url'),'media_urls':post.get('media_urls',[]),'is_video':post.get('is_video') or post.get('post_type')=='video'}

def client_module():
    if not (REPOSITORY/'scraper'/'reddit_client.py').exists():raise RuntimeError('Pinned Reddit client is missing')
    os.environ.setdefault('REDDIT_USER_AGENT','AAKASHTIGER-GTA6-Research/1.0 (single-user local workflow)')
    sys.path.insert(0,str(REPOSITORY))
    spec=importlib.util.spec_from_file_location('gta_reddit_client',REPOSITORY/'scraper'/'reddit_client.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def collect(source):
    module=client_module()
    client=module.RedditClient()
    try:
        client.validate()
    except module.RedditAPIError:
        client.close()
        folder=ROOT/'data'/'reddit-imports'
        rows=[]
        for file in sorted(folder.glob('*.json')) if folder.exists() else []:
            if file.stat().st_size>20*1024*1024:continue
            data=json.loads(file.read_text(encoding='utf-8-sig'))
            for post in data.get('posts',[]):
                if post.get('subreddit','').lower()!=source['subreddit'].lower():continue
                record=normalize(post,source,post.get('observed_at') or data.get('exported_at'))
                if record:rows.append(record)
        if not rows:
            raise RuntimeError('Reddit scraper requires approved API credentials; no browser-export records are available for this subreddit. No anonymous bypass was attempted.') from None
        return rows
    try:
        subreddit=module.normalize_target(source['subreddit'])
        payload=client.get_json(f'https://oauth.reddit.com/r/{subreddit}/hot?limit=30&raw_json=1',retries=1)
        return [r for x in module.listing_children(payload) if (r:=normalize(x['data'],source))]
    finally:client.close()
