import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import social.api as api
import social.credentials as credentials
import social.delivery as delivery
import social.google_auth as google_auth
import social.instagram as instagram
import social.instagram_auth as instagram_auth
import social.perf as perf
import social.youtube as youtube
import social_cli
from social_cli import match_video, reviewed
from top5_engine import digest, write
from urllib.parse import parse_qs, urlparse


def response(status=200, body=None, headers=None):
    raw = json.dumps(body).encode() if body is not None else b''
    return api.Response(status, headers or {}, raw)


class YouTubeScheduling(unittest.TestCase):
    def test_schedule_keeps_the_channel_offset(self):
        self.assertEqual(youtube.publish_at('2026-11-21T13:00:00+05:30'), '2026-11-21T13:00:00+05:30')

    def test_naive_or_bad_times_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'UTC offset'):
            youtube.publish_at('2026-11-21T13:00:00')
        with self.assertRaisesRegex(ValueError, 'ISO 8601'):
            youtube.publish_at('tomorrow')

    def test_scheduled_upload_must_start_private(self):
        client = youtube.YouTube({'client_id': 'a', 'client_secret': 'b', 'refresh_token': 'c'})
        with self.assertRaisesRegex(ValueError, 'must start private'):
            client.upload('unused.mp4', 'Title', '', when='2026-11-21T13:00:00+05:30', privacy='public')


class YouTubeUpload(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.video = Path(self.temp.name) / 'short.mp4'
        self.video.write_bytes(b'video-bytes')
        self.calls = []

        def fake(method, url, **kwargs):
            self.calls.append((method, url, kwargs))
            if url == youtube.TOKEN_URL:
                return response(body={'access_token': 'token', 'expires_in': 3600})
            if method == 'POST' and url.startswith(youtube.UPLOAD):
                return response(headers={'Location': 'https://upload.example/session'})
            if method == 'PUT' and url == 'https://upload.example/session':
                return response(201, {'id': 'gULUw2IVTvI'})
            raise AssertionError(f'unexpected {method} {url}')

        self.patch = patch('social.api.request', side_effect=fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_upload_uses_resumable_session_and_private_schedule(self):
        client = youtube.YouTube({'client_id': 'a', 'client_secret': 'b', 'refresh_token': 'c'})
        result = client.upload(self.video, 'A title', 'description',
                               tags=['GTA6', '#Shorts'], when='2026-11-21T13:00:00+05:30')
        init = next(kwargs for method, url, kwargs in self.calls if method == 'POST' and url.startswith(youtube.UPLOAD))
        metadata = init['json_body']
        self.assertEqual(metadata['status'], {'privacyStatus': 'private',
                                              'selfDeclaredMadeForKids': False,
                                              'publishAt': '2026-11-21T13:00:00+05:30'})
        self.assertEqual(metadata['snippet']['tags'], ['GTA6', 'Shorts'])
        put = next(kwargs for method, url, kwargs in self.calls if method == 'PUT')
        self.assertEqual(put['body'], b'video-bytes')
        self.assertEqual(put['headers']['Content-Range'], 'bytes 0-10/11')
        token = next(kwargs for method, url, kwargs in self.calls if url == youtube.TOKEN_URL)
        self.assertEqual(token['headers']['Content-Type'], 'application/x-www-form-urlencoded')
        self.assertIn(b'grant_type=refresh_token', token['body'])
        self.assertEqual(result['id'], 'gULUw2IVTvI')
        self.assertEqual(result['url'], 'https://www.youtube.com/shorts/gULUw2IVTvI')


class InstagramContract(unittest.TestCase):
    def test_local_or_private_urls_are_refused(self):
        for value in ('file:///C:/video.mp4', 'http://example.com/v.mp4',
                      'https://localhost/v.mp4', 'https://192.168.1.9/v.mp4'):
            with self.assertRaises(ValueError):
                instagram.public_url(value)

    def test_reel_container_publish_and_insights(self):
        calls = []

        def fake(method, url, **kwargs):
            calls.append((method, url, kwargs))
            if '/v27.0/123/media?' in url or url.endswith('/v27.0/123/media'):
                return response(body={'id': 'container-1'})
            if 'fields=status_code' in url:
                return response(body={'status_code': 'FINISHED'})
            if 'media_publish' in url:
                return response(body={'id': 'media-9'})
            if 'fields=permalink' in url:
                return response(body={'permalink': 'https://www.instagram.com/reel/media-9/'})
            if '/insights?' in url:
                return response(body={'data': [
                    {'name': 'views', 'total_value': {'value': 1200}},
                    {'name': 'reach', 'values': [{'value': 900}]},
                ]})
            raise AssertionError(f'unexpected {method} {url}')

        with patch('social.api.request', side_effect=fake):
            client = instagram.Instagram({'access_token': 't', 'ig_user_id': '123'})
            container = client.create_reel('https://cdn.example/v.mp4', 'caption')
            self.assertEqual(container, 'container-1')
            client.wait(container, timeout=1, interval=0)
            media = client.publish(container)
            self.assertEqual(media, 'media-9')
            self.assertEqual(client.insights(media), {'views': 1200, 'reach': 900})
        create = next(kwargs for method, url, kwargs in calls if url.endswith('/v27.0/123/media'))
        self.assertEqual(create['json_body']['media_type'], 'REELS')

    def test_resumable_upload_sends_the_local_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / 'short.mp4'
            video.write_bytes(b'local-reel-bytes')
            calls = []

            def fake(method, url, **kwargs):
                calls.append((method, url, kwargs))
                if url.endswith('/v27.0/123/media'):
                    return response(body={'id': 'container-2'})
                if url.startswith(instagram.UPLOAD_HOST):
                    return response(body={'success': True, 'message': 'uploaded'})
                raise AssertionError(f'unexpected {method} {url}')

            with patch('social.api.request', side_effect=fake):
                client = instagram.Instagram({'access_token': 't', 'ig_user_id': '123'})
                container = client.create_reel_upload('caption')
                client.upload_video(container, video)
            create = next(kwargs for method, url, kwargs in calls if url.endswith('/v27.0/123/media'))
            self.assertEqual(create['json_body']['upload_type'], 'resumable')
            self.assertNotIn('video_url', create['json_body'])
            upload = next(kwargs for method, url, kwargs in calls
                          if url.startswith(instagram.UPLOAD_HOST))
            self.assertEqual(upload['body'], b'local-reel-bytes')
            self.assertEqual(upload['headers']['Authorization'], 'OAuth t')
            self.assertEqual(upload['headers']['file_size'], str(len(b'local-reel-bytes')))
            self.assertEqual(upload['headers']['offset'], '0')


class InstagramPublish(unittest.TestCase):
    def test_default_publishes_the_local_export_through_a_resumable_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / 'project'
            project.mkdir()
            export = project / 'short.mp4'
            export.write_bytes(b'reviewed-bytes')
            item = {'kind': 'episode', 'folder': root, 'project': project,
                    'state_path': root / 'state.json', 'receipt_path': root / 'publication-receipt.json'}
            calls = {}

            class FakeInstagram:
                def __init__(self, value):
                    pass

                def account(self):
                    return {'username': 'aakashtiger10'}

                def create_reel(self, *args, **kwargs):
                    raise AssertionError('hosted path must not be used by default')

                def create_reel_upload(self, caption):
                    calls['caption'] = caption
                    return 'container-1'

                def upload_video(self, container, path):
                    calls['upload'] = (container, Path(path))
                    return {'success': True}

                def wait(self, container, timeout):
                    calls['wait'] = (container, timeout)

                def publish(self, container):
                    return 'media-1'

                def permalink(self, media):
                    return {'permalink': 'https://www.instagram.com/reel/media-1/'}

            args = SimpleNamespace(authorized=True, video_url=None, wait=60, episode='e',
                                   batch=None, clip=None, from_queue=True)
            with patch.object(social_cli, 'target', return_value=item), \
                 patch.object(social_cli, 'reviewed', return_value=(export, 'sha')), \
                 patch.object(social_cli, 'metadata', return_value=('title', 'desc', 'caption')), \
                 patch.object(social_cli, 'handle', return_value='@aakashtiger10'), \
                 patch.object(social_cli, 'record', return_value={'status': 'published'}), \
                 patch.object(social_cli.credentials, 'platform',
                              return_value={'access_token': 't', 'ig_user_id': '1'}), \
                 patch.object(social_cli.delivery, 'instagram_source',
                              return_value=(export, {'variant': False, 'master_sha256': 'sha',
                                                     'upload_sha256': 'sha'})), \
                 patch.object(social_cli.instagram, 'Instagram', FakeInstagram):
                result = social_cli.instagram_publish(args)
            self.assertEqual(result['method'], 'resumable-upload')
            self.assertEqual(calls['caption'], 'caption')
            self.assertEqual(calls['upload'], ('container-1', export))
            self.assertEqual(calls['wait'], ('container-1', 60))
            evidence = json.loads((project / 'instagram-publish-response.json').read_text())
            self.assertEqual(evidence['method'], 'resumable-upload')
            self.assertEqual(evidence['export_sha256'], 'sha')
            self.assertEqual(evidence['delivery']['upload_sha256'], 'sha')
            self.assertIsNone(evidence['video_url'])


class DeliveryCopy(unittest.TestCase):
    def test_short_master_is_uploaded_unchanged(self):
        info = {'seconds': 30.0, 'width': 1080, 'height': 1920, 'bytes': 40_000_000}
        self.assertFalse(delivery.needs_variant(info))

    def test_long_master_needs_the_downscaled_copy(self):
        info = {'seconds': 85.5, 'width': 1080, 'height': 1920, 'bytes': 100_000_000}
        self.assertTrue(delivery.needs_variant(info))
        self.assertIn('720x1280', delivery.reason(info))

    def test_oversized_frame_needs_the_downscaled_copy(self):
        info = {'seconds': 20.0, 'width': 2160, 'height': 3840, 'bytes': 10}
        self.assertTrue(delivery.needs_variant(info))

    def test_source_returns_master_when_no_variant_is_needed(self):
        with tempfile.TemporaryDirectory() as folder:
            export = Path(folder) / 'short.mp4'
            export.write_bytes(b'master')
            with patch.object(delivery, 'probe',
                              return_value={'seconds': 30.0, 'width': 1080, 'height': 1920,
                                            'bytes': 6}):
                source, record = delivery.instagram_source(export, Path(folder))
            self.assertEqual(source, export)
            self.assertFalse(record['variant'])
            self.assertEqual(record['upload_sha256'], record['master_sha256'])


class PerformanceStore(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'social-performance.json'

    def tearDown(self):
        self.temp.cleanup()

    def test_unknown_and_invalid_counters_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            perf.record('youtube', 'https://youtube.com/shorts/abc123', {'plays': 4}, 'test', path=self.path)
        with self.assertRaisesRegex(ValueError, 'non-negative'):
            perf.record('youtube', 'https://youtube.com/shorts/abc123', {'views': -1}, 'test', path=self.path)
        with self.assertRaisesRegex(ValueError, 'non-negative'):
            perf.record('youtube', 'https://youtube.com/shorts/abc123', {'views': float('nan')}, 'test', path=self.path)
        with self.assertRaisesRegex(ValueError, 'No usable'):
            perf.record('youtube', 'https://youtube.com/shorts/abc123', {'likes': None}, 'test', path=self.path)

    def test_two_samples_measure_growth_and_none_stays_absent(self):
        perf.record('youtube', 'https://youtube.com/shorts/abc123', {'views': 100, 'likes': 5},
                    'test', observed_at='2026-11-21T10:00:00+05:30', path=self.path)
        perf.record('youtube', 'https://youtube.com/shorts/abc123', {'views': 400, 'comments': 7},
                    'test', observed_at='2026-11-21T12:00:00+05:30', path=self.path)
        result = perf.growth('youtube', 'https://youtube.com/shorts/abc123', path=self.path)
        self.assertEqual(result['state'], 'measured')
        self.assertEqual(result['field'], 'views')
        self.assertEqual(result['delta'], 300)
        self.assertEqual(result['hours'], 2.0)
        self.assertEqual(result['per_hour'], 150.0)
        rows = perf.history('youtube', 'https://youtube.com/shorts/abc123', path=self.path)
        self.assertNotIn('likes', rows[1])

    def test_one_sample_is_only_a_snapshot(self):
        perf.record('instagram', 'https://www.instagram.com/reel/abc/', {'views': 10}, 'test', path=self.path)
        result = perf.growth('instagram', 'https://www.instagram.com/reel/abc/', path=self.path)
        self.assertEqual(result['state'], 'snapshot')
        self.assertNotIn('per_hour', result)


class Credentials(unittest.TestCase):
    def test_missing_file_reports_readiness_without_creating_one(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / 'social.json'
            with patch.object(credentials, 'path', return_value=missing):
                self.assertFalse(credentials.presence()['youtube']['ready'])
                with self.assertRaisesRegex(ValueError, 'No social credentials'):
                    credentials.platform('youtube')
            self.assertFalse(missing.exists())

    def test_incomplete_block_names_the_missing_field(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'social.json'
            file.write_text(json.dumps({'youtube': {'client_id': 'a', 'client_secret': 'b'}}))
            with patch.object(credentials, 'path', return_value=file):
                with self.assertRaisesRegex(ValueError, 'refresh_token'):
                    credentials.platform('youtube')
                self.assertEqual(credentials.presence()['youtube']['missing'], ['refresh_token'])


class ReviewGate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        (self.project / 'short.mp4').write_bytes(b'final-render')
        self.sha = digest(self.project / 'short.mp4')
        write(self.project / 'audio-review.json', {'passed': True, 'export_sha256': self.sha})
        write(self.project / 'visual-review.json', {'passed': True, 'export_sha256': self.sha})
        write(self.root / 'state.json', {'status': 'ready', 'export_sha256': self.sha})
        write(self.root / 'publication-receipt.json', {'youtube': {'status': 'not_published'},
                                                       'instagram': {'status': 'not_published'}})
        self.item = {'kind': 'episode', 'folder': self.root, 'project': self.project,
                     'state_path': self.root / 'state.json',
                     'receipt_path': self.root / 'publication-receipt.json'}

    def tearDown(self):
        self.temp.cleanup()

    def test_current_reviewed_export_passes(self):
        export, sha = reviewed(self.item, 'youtube')
        self.assertEqual(export, self.project / 'short.mp4')
        self.assertEqual(sha, self.sha)

    def test_changed_export_is_refused(self):
        (self.project / 'short.mp4').write_bytes(b'changed-after-review')
        with self.assertRaisesRegex(ValueError, 'changed since review'):
            reviewed(self.item, 'youtube')

    def test_stale_visual_review_is_refused(self):
        write(self.project / 'visual-review.json', {'passed': False, 'export_sha256': self.sha})
        with self.assertRaisesRegex(ValueError, 'visual-review.json'):
            reviewed(self.item, 'youtube')

    def test_already_published_platform_is_refused(self):
        write(self.root / 'publication-receipt.json',
              {'youtube': {'status': 'published', 'url': 'https://youtube.com/shorts/abc123'},
               'instagram': {'status': 'not_published'}})
        with self.assertRaisesRegex(ValueError, 'do not duplicate'):
            reviewed(self.item, 'youtube')
        self.assertEqual(reviewed(self.item, 'instagram')[1], self.sha)

    def test_publishing_state_can_resume_the_unfinished_destination(self):
        write(self.root / 'state.json', {'status': 'publishing', 'export_sha256': self.sha})
        write(self.root / 'publication-receipt.json',
              {'youtube': {'status': 'published', 'url': 'https://youtube.com/shorts/abc123'},
               'instagram': {'status': 'not_published'}})
        self.assertEqual(reviewed(self.item, 'instagram')[1], self.sha)
        with self.assertRaisesRegex(ValueError, 'do not duplicate'):
            reviewed(self.item, 'youtube')

    def test_fully_published_state_is_not_reopened(self):
        write(self.root / 'state.json', {'status': 'published', 'export_sha256': self.sha})
        with self.assertRaisesRegex(ValueError, 'awaiting publication'):
            reviewed(self.item, 'instagram')


class GoogleLogin(unittest.TestCase):
    def test_desktop_client_parsing(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder) / 'client.json'
            good.write_text(json.dumps({'installed': {'client_id': 'a', 'client_secret': 'b', 'project_id': 'p'}}))
            self.assertEqual(google_auth.client(good)['project_id'], 'p')
            web = Path(folder) / 'web.json'
            web.write_text(json.dumps({'web': {'client_id': 'a'}}))
            with self.assertRaisesRegex(ValueError, 'Desktop app'):
                google_auth.client(web)
            with self.assertRaisesRegex(ValueError, 'not found'):
                google_auth.client(Path(folder) / 'missing.json')

    def test_auth_url_requests_offline_consent_with_pkce(self):
        url = google_auth.auth_url({'client_id': 'cid', 'client_secret': 'cs'},
                                   'http://127.0.0.1:5555/', 'state-1', 'challenge-1')
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query['access_type'], ['offline'])
        self.assertEqual(query['prompt'], ['consent'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertIn('youtube.upload', query['scope'][0])
        self.assertEqual(query['redirect_uri'], ['http://127.0.0.1:5555/'])

    def test_missing_refresh_token_is_an_error(self):
        with patch('social.api.request', return_value=response(body={'access_token': 'a'})):
            with self.assertRaisesRegex(ValueError, 'no refresh token'):
                google_auth.exchange({'client_id': 'a', 'client_secret': 'b'}, 'code',
                                     'verifier', 'http://127.0.0.1:1/')

    def test_save_preserves_other_platforms(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'social.json'
            file.write_text(json.dumps({'instagram': {'access_token': 'ig', 'ig_user_id': '9'}}))
            google_auth.save({'client_id': 'a', 'client_secret': 'b'},
                             {'refresh_token': 'r'}, {'id': 'UC123'}, path=file)
            value = json.loads(file.read_text())
            self.assertEqual(value['instagram']['access_token'], 'ig')
            self.assertEqual(value['youtube']['refresh_token'], 'r')
            self.assertEqual(value['youtube']['channel_id'], 'UC123')


class InstagramLogin(unittest.TestCase):
    def setUp(self):
        def fake(method, url, **kwargs):
            if '/oauth/access_token?' in url:
                return response(body={'access_token': 'long-token', 'expires_in': 5184000})
            if '/me/accounts?' in url:
                return response(body={'data': [
                    {'id': 'page1', 'access_token': 'page-token',
                     'instagram_business_account': {'id': '1789', 'username': 'aakashtiger10'}},
                    {'id': 'page2', 'access_token': 'other-page-token',
                     'instagram_business_account': {'id': '1790', 'username': 'someoneelse'}},
                ]})
            raise AssertionError(url)
        self.patch = patch('social.api.request', side_effect=fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_login_matches_username_and_preserves_youtube(self):
        with tempfile.TemporaryDirectory() as folder:
            setup = Path(folder) / 'setup.json'
            setup.write_text(json.dumps({'app_id': '1', 'app_secret': 's', 'short_token': 'short'}))
            file = Path(folder) / 'social.json'
            file.write_text(json.dumps({'youtube': {'refresh_token': 'y'}}))
            result = instagram_auth.login(setup, '@aakashtiger10')
            instagram_auth.save(result, path=file)
            value = json.loads(file.read_text())
            self.assertEqual(value['instagram']['ig_user_id'], '1789')
            self.assertEqual(value['instagram']['access_token'], 'page-token')
            self.assertEqual(value['instagram']['user_access_token'], 'long-token')
            self.assertEqual(value['instagram']['page_id'], 'page1')
            self.assertTrue(value['instagram']['token_expires_at'])
            self.assertEqual(value['youtube']['refresh_token'], 'y')

    def test_unlinked_account_refuses_to_save_a_guess(self):
        with tempfile.TemporaryDirectory() as folder:
            setup = Path(folder) / 'setup.json'
            setup.write_text(json.dumps({'app_id': '1', 'app_secret': 's', 'short_token': 'short'}))
            with self.assertRaisesRegex(ValueError, 'Found 0'):
                instagram_auth.login(setup, '@nobody')

    def test_refresh_extends_the_user_token_and_relinks_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'social.json'
            file.write_text(json.dumps({'youtube': {'refresh_token': 'y'}, 'instagram': {
                'access_token': 'old-page-token', 'user_access_token': 'old-user-token',
                'ig_user_id': '1789', 'page_id': 'page1', 'username': 'aakashtiger10',
                'app_id': '1', 'app_secret': 's'}}))
            result = instagram_auth.refresh(path=file)
            value = json.loads(file.read_text())
            self.assertEqual(value['instagram']['access_token'], 'page-token')
            self.assertEqual(value['instagram']['user_access_token'], 'long-token')
            self.assertEqual(value['youtube']['refresh_token'], 'y')
            self.assertEqual(result['account']['username'], 'aakashtiger10')
            self.assertTrue(result['expires_at'])


class InstagramMedia(unittest.TestCase):
    def test_account_reads_id_and_username_without_removed_fields(self):
        def fake(method, url, **kwargs):
            self.assertNotIn('account_type', url)
            return response(body={'id': '1789', 'username': 'aakashtiger10'})
        with patch('social.api.request', side_effect=fake):
            client = instagram.Instagram({'access_token': 't', 'ig_user_id': '1789'})
            self.assertEqual(client.account(), {'id': '1789', 'username': 'aakashtiger10'})

    def test_shortcode_resolves_to_the_numeric_media_id(self):
        def fake(method, url, **kwargs):
            if '/media?' in url:
                return response(body={'data': [
                    {'id': '1789', 'shortcode': 'ABC123', 'permalink': 'https://www.instagram.com/reel/ABC123/'},
                ]})
            raise AssertionError(url)
        with patch('social.api.request', side_effect=fake):
            client = instagram.Instagram({'access_token': 't', 'ig_user_id': '42'})
            self.assertEqual(client.find_media('https://www.instagram.com/reel/ABC123/')['id'], '1789')
            with self.assertRaisesRegex(ValueError, 'No Instagram media'):
                client.find_media('https://www.instagram.com/reel/ZZZ999/')

    def test_tokens_are_redacted_from_errors(self):
        text = api.redact('GET https://graph.example/x?access_token=SECRET&id=1')
        self.assertNotIn('SECRET', text)
        self.assertIn('access_token=REDACTED', text)


class Reconcile(unittest.TestCase):
    def test_minor_description_edit_still_matches(self):
        title = 'He Said My Bad... Then WrestleMania | GTA 6'
        live = ' '.join(f'word{index}' for index in range(60))
        local = live + ' Source window: 0.0-30.0s'
        videos = [{'id': 'gULUw2lVTvI', 'snippet': {'title': title, 'description': live}}]
        matches = match_video(videos, title, local)
        self.assertEqual(len(matches), 1)
        self.assertGreaterEqual(matches[0]['ratio'], 0.95)

    def test_different_title_or_description_is_not_matched(self):
        videos = [{'id': 'a', 'snippet': {'title': 'A different title', 'description': 'x y z'}}]
        self.assertEqual(match_video(videos, 'Expected title', 'x y z'), [])
        self.assertEqual(match_video(videos, 'A different title', 'completely other words here'), [])

    def test_ambiguous_match_refuses_to_guess(self):
        video = {'id': 'a', 'snippet': {'title': 'Same title', 'description': 'same words here'}}
        self.assertEqual(len(match_video([video, dict(video, id='b')], 'Same title', 'same words here')), 2)

    def test_corrects_a_mistyped_id_and_keeps_the_correction_record(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / 'project'
            project.mkdir()
            title = 'He Said My Bad... Then WrestleMania | GTA 6'
            live = ' '.join(f'word{index}' for index in range(60))
            description = live + ' Source window: 0.0-30.0s'
            write(project / 'publish-metadata.json', {'title': title})
            (project / 'youtube-description.txt').write_text(description, encoding='utf-8')
            write(root / 'publication-receipt.json', {'youtube': {
                'status': 'published', 'url': 'https://youtube.com/shorts/gULUw2IVTvI',
                'account': '@AAKASHTIGER', 'evidence': 'proof.png'}})
            item = {'kind': 'episode', 'folder': root, 'project': project,
                    'state_path': root / 'state.json', 'receipt_path': root / 'publication-receipt.json'}
            video = {'id': 'gULUw2lVTvI', 'snippet': {'title': title, 'description': live},
                     'status': {'privacyStatus': 'private', 'publishAt': '2026-11-21T07:30:00Z'}}
            args = SimpleNamespace(episode='episode', batch=None, clip=None, apply=True)
            with patch.object(social_cli, 'target', return_value=item), \
                 patch.object(social_cli, 'channel_videos', return_value=[video]), \
                 patch.object(social_cli.credentials, 'platform', return_value={
                     'client_id': 'a', 'client_secret': 'b', 'refresh_token': 'c'}):
                result = social_cli.reconcile(args)
            self.assertEqual(result['action'], 'correct')
            receipt = json.loads((root / 'publication-receipt.json').read_text())
            self.assertEqual(receipt['youtube']['url'], 'https://www.youtube.com/shorts/gULUw2lVTvI')
            self.assertEqual(receipt['youtube']['corrections'][0]['from'],
                             'https://youtube.com/shorts/gULUw2IVTvI')
            self.assertEqual(receipt['youtube']['evidence'], 'proof.png')


class ScheduleOnlyMode(unittest.TestCase):
    """Nothing in schedule-only mode may publish straight from the CLI."""

    def test_upload_without_a_slot_is_refused(self):
        args = SimpleNamespace(authorized=True, episode='e', batch=None, clip=None,
                               publish_at=None, privacy='private', no_notify=False)
        with patch.object(social_cli, 'settings', return_value={'schedule_only': True}):
            with self.assertRaisesRegex(ValueError, 'Schedule-only mode'):
                social_cli.youtube_upload(args)

    def test_instagram_direct_post_is_refused(self):
        args = SimpleNamespace(authorized=True, episode='e', batch=None, clip=None,
                               video_url=None, wait=60)
        with patch.object(social_cli, 'settings', return_value={'schedule_only': True}):
            with self.assertRaisesRegex(ValueError, 'release queue'):
                social_cli.instagram_publish(args)

    def test_queue_worker_is_allowed(self):
        args = SimpleNamespace(authorized=True, episode='e', batch=None, clip=None,
                               video_url=None, wait=60, from_queue=True)
        with patch.object(social_cli, 'settings', return_value={'schedule_only': True}), \
             patch.object(social_cli, 'target', side_effect=RuntimeError('reached the queue path')):
            with self.assertRaisesRegex(RuntimeError, 'queue path'):
                social_cli.instagram_publish(args)


if __name__ == '__main__':
    unittest.main()
