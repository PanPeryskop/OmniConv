import http.client
import logging
import os
import re
import urllib.request

from flask import Blueprint, Response, current_app, render_template, request

from ..services.captions import as_markdown
from ..services.job_registry import registry
from ..services.video_downloader import DownloadError, VideoDownloaderService
from ..utils.cookies import remove_quietly, request_cookie_file
from ..utils.remote import url_opener
from .api_anki import keep_text
from .api_common import api_response, json_body, text_field
from .media_jobs import MediaJobs, answered, crash, download_failure, failure, invalid_url, request_url, url_error

logger = logging.getLogger(__name__)

youtube_bp = Blueprint('youtube', __name__)

MAX_THUMBNAIL_BYTES = 8 * 1024 * 1024
THUMBNAIL_TYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif')

downloads = MediaJobs('youtube', 3)
downloads.add_routes(youtube_bp)
JOBS = downloads.jobs


def shared_cookies_file():
    if not request.environ.get('omniconv.local'):
        return None
    path = os.path.join(str(current_app.config['BASE_DIR']), 'cookies.txt')
    return path if os.path.exists(path) else None


def format_label(format_id):
    if not format_id or format_id in ('best', 'bestvideo+bestaudio/best'):
        return 'best'
    if format_id == 'bestaudio/best':
        return 'mp3'
    match = re.search(r'height<=(\d+)', format_id)
    if match:
        return f"{match.group(1)}p"
    return format_id


@youtube_bp.route('/youtube')
def index():
    return render_template('youtube.html')


@youtube_bp.route('/api/thumbnail')
def thumbnail():
    url = request.args.get('url', '')
    if url_error(url):
        return '', 404
    try:
        with url_opener().open(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=10) as answer:
            kind, data = answer.headers.get_content_type(), answer.read(MAX_THUMBNAIL_BYTES + 1)
    except (OSError, ValueError, http.client.HTTPException):
        return '', 404
    if kind not in THUMBNAIL_TYPES or len(data) > MAX_THUMBNAIL_BYTES:
        return '', 404
    return Response(data, mimetype=kind, headers={'Cache-Control': 'private, max-age=86400'})


@youtube_bp.route('/api/youtube/info', methods=['POST'])
def get_info():
    data = json_body()
    url = request_url(data)
    problem = url_error(url)
    if problem:
        return invalid_url(problem)

    cookie_file = request_cookie_file(data)
    try:
        service = VideoDownloaderService(
            current_app.config['OUTPUT_FOLDER'],
            cookies_file=cookie_file or shared_cookies_file()
        )
        info = service.get_video_info(url)

        return answered(**info)

    except DownloadError as error:
        return download_failure(error, platform=service.detect_platform(url))

    except Exception as error:
        logger.exception('Video details could not be read')
        return crash(error)

    finally:
        remove_quietly(cookie_file)


@youtube_bp.route('/api/youtube/captions', methods=['POST'])
def video_captions():
    data = json_body()
    url = request_url(data)
    problem = url_error(url)
    if problem:
        return invalid_url(problem)

    cookie_file = request_cookie_file(data)
    try:
        service = VideoDownloaderService(
            current_app.config['OUTPUT_FOLDER'],
            cookies_file=cookie_file or shared_cookies_file()
        )
        found = service.get_captions(url)
        title = ' '.join(found['title'].split())
        source = keep_text(title, as_markdown(title, found['cues'], found['chapters']))
        return api_response(data={**source, 'title': title, 'cues': found['cues']})

    except DownloadError as error:
        return download_failure(error)

    except Exception as error:
        logger.exception('Captions could not be read')
        return crash(error)

    finally:
        remove_quietly(cookie_file)


@youtube_bp.route('/api/youtube/download', methods=['POST'])
def download():
    data = json_body()
    url = request_url(data)
    format_id = text_field(data, 'format_id', 200) or None
    is_playlist = data.get('is_playlist', data.get('playlist', False))

    problem = url_error(url)
    if problem:
        return invalid_url(problem)

    cookie_file = request_cookie_file(data)
    cookies = cookie_file or shared_cookies_file()
    folder = current_app.config['OUTPUT_FOLDER']

    def fetch(is_cancelled, progress_hook):
        service = VideoDownloaderService(folder, cookies_file=cookies, is_cancelled=is_cancelled)
        work = service.download_playlist if is_playlist else service.download_video
        path = work(url, format_id, progress_hook=progress_hook)
        return path, {'missing': service.missing, 'wanted': service.playlist_size} if service.missing else {}

    label = text_field(data, 'label', 40) or format_label(format_id)
    return downloads.start(url, text_field(data, 'title', 300), ('playlist:' if is_playlist else '') + label, fetch, cookie_file)


def free_path(folder, stem, extension, current):
    path, counter = os.path.join(folder, stem + extension), 2
    while os.path.exists(path) and not os.path.samefile(path, current):
        path = os.path.join(folder, f'{stem} ({counter}){extension}')
        counter += 1
    return path


@youtube_bp.route('/api/youtube/smart-rename/<job_id>', methods=['POST'])
def smart_rename_youtube(job_id):
    job = downloads.finished(job_id)
    if not job:
        return failure('File not ready', 404)
    path, extension = job['path'], os.path.splitext(job['filename'])[1]
    try:
        from ..services.llm import LLMService
        stem = LLMService().clean_name(job['filename']).removesuffix(extension)
        stem = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '', stem).strip(' .')[:170].strip(' .') or os.path.splitext(job['filename'])[0]
        renamed = free_path(os.path.dirname(path), stem, extension, path)
        os.rename(path, renamed)
    except Exception as error:
        logger.exception('The file could not be renamed')
        return crash(error)
    name = os.path.basename(renamed)
    downloads.update(job_id, path=renamed, filename=name)
    registry.move_output(job_id, renamed)
    return answered(new_name=name)
