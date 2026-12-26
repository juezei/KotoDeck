"""Local acceptance only. Use a disposable environment with WsgiDAV, cheroot and Pillow.

python -m pip install WsgiDAV==4.4.1 cheroot==11.1.2 Pillow
python scripts/verify_webdav.py [ButterflySoup-2.20-pc/game/saves]
"""
from contextlib import contextmanager
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import socketserver
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def interrupt_first_upload(port):
    """Forward real requests to WsgiDAV, severing the first PUT halfway through."""
    interrupted = threading.Event()

    class Relay(socketserver.StreamRequestHandler):
        def handle(self):
            request = self.rfile.readline()
            headers = []
            length = 0
            while line := self.rfile.readline():
                headers.append(line)
                if not line.strip():
                    break
                if line.lower().startswith(b'content-length:'):
                    length = int(line.split(b':', 1)[1])
            with socket.create_connection(('127.0.0.1', port), timeout=10) as upstream:
                upstream.sendall(request + b''.join(headers))
                if request.startswith(b'PUT ') and length and not interrupted.is_set():
                    upstream.sendall(self.rfile.read(length // 2))
                    interrupted.set()
                    upstream.shutdown(socket.SHUT_WR)
                    # Let the server finish reporting the incomplete request before disconnecting.
                    while upstream.recv(65536):
                        continue
                    return
                if length:
                    upstream.sendall(self.rfile.read(length))
                while chunk := upstream.recv(65536):
                    self.wfile.write(chunk)

    with socketserver.ThreadingTCPServer(('127.0.0.1', 0), Relay) as relay:
        thread = threading.Thread(target=relay.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{relay.server_address[1]}/dav/'
            assert interrupted.is_set()
        finally:
            relay.shutdown()
            thread.join(5)


@contextmanager
def services(root, password):
    os.environ['KOTODECK_PROJECTS_DIR'] = str(root / 'projects')
    os.environ['KOTODECK_DISABLE_AUTO_SCRAPE'] = '1'
    from server.app import Handler
    from cheroot.wsgi import Server
    from wsgidav.wsgidav_app import WsgiDAVApp

    remote = root / 'dav'
    remote.mkdir()
    dav = WsgiDAVApp({
        'provider_mapping': {'/dav': str(remote)}, 'verbose': 0,
        'simple_dc': {'user_mapping': {'*': {'player': {'password': password}}}},
        'http_authenticator': {'accept_digest': False, 'default_to_digest': False},
    })
    service = Server(('127.0.0.1', 0), dav)
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as api:
        service.prepare()
        threads = [threading.Thread(target=fn, daemon=True) for fn in (service.serve, api.serve_forever)]
        for thread in threads:
            thread.start()
        try:
            yield api.server_port, service.bind_addr[1]
        finally:
            api.shutdown()
            service.stop()
            for thread in threads:
                thread.join(5)
                assert not thread.is_alive()


def verify(root, source, password, api_port, dav_port):
    headers = {'Content-Type': 'application/json'}

    def api(path, body=None, expected=200):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f'http://127.0.0.1:{api_port}/api/{path}', data, headers)
        try:
            response = urllib.request.urlopen(request, timeout=35)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            raw = response.read()
            assert password.encode() not in raw
            result = json.loads(raw)
            assert response.status == expected, (path, response.status, result.get('error'))
            return result

    headers['X-NT-Token'] = api('auth/handshake')['token']
    game = root / source.parents[1].name
    saves = game / 'game' / 'saves'
    shutil.copytree(source, saves)
    project = api('projects/open', {'game_dir': str(game), 'engine': 'renpy'})['project']
    pid = project['id']
    cloud = 'saves/cloud/'
    cfg = {'webdav_url': f'http://127.0.0.1:{dav_port}/dav/', 'webdav_user': 'player',
           'webdav_pass': password, 'webdav_dir': '云端 备份/KotoDeck'}
    masked = api('settings', cfg)['settings']['webdav_pass']
    assert '****' in masked
    assert api(cloud + 'test', {'webdav_pass': masked})['ok']
    assert 'https://' in api(cloud + 'test', {'webdav_url': 'example.invalid/dav'}, 400)['error']
    failure = api(cloud + 'test', {'webdav_pass': secrets.token_hex()}, 400)['error']
    print('401:', failure[:100])
    with socket.socket() as offline:
        offline.bind(('127.0.0.1', 0))
        dead = f'http://127.0.0.1:{offline.getsockname()[1]}/dav/'
        error = api(cloud + 'test', {'webdav_url': dead}, 400)['error']
        assert '网络' in error and '重试' in error, error
        assert api(f'projects/{pid}/cloud-sync', {'webdav_url': dead}, 400)['error'] == error
        assert api(cloud + 'sync', {'webdav_url': dead}, 400)['error'] == error
        print('PASS offline, wrong credentials, missing scheme:', error)

    def backup():
        return api('saves/backup', {'project_id': pid, 'save_dir': str(saves),
                                    'game_version': game.name})['backup']

    def sync(direction='both', expected=200, **kwargs):
        result = api(cloud + 'sync', {'direction': direction, 'project_id': pid, **kwargs}, expected)
        return result['result'] if expected == 200 else result['error']

    snap = backup()
    name = snap['filename']
    vault = Path(api('saves')['vault_dir'])
    assert vault.is_relative_to(root)
    local = vault / name
    remote = root / 'dav' / cfg['webdav_dir'] / pid / 'saves' / name
    assert sync('upload')['uploaded'] == [f'{pid}/saves/{name}']
    original = local.read_bytes()
    assert original == remote.read_bytes()
    print('SHA-256', snap['game_version'], snap['file_count'], sha256(original).hexdigest())
    assert '账号' in failure and '密码' in failure
    listed = api(cloud + 'list', {'project_id': pid})['files']
    assert [item['path'] for item in listed] == [f'{pid}/saves/{name}'], listed
    with zipfile.ZipFile(remote) as archive:
        meta = json.loads(archive.read('nexttrans_save_meta.json'))
        assert not meta.get('source_dir') and meta['id'] == snap['id']
        assert meta['game_version'] == game.name and not archive.testzip()
    repeat = sync()
    assert not repeat['uploaded'] and not repeat['downloaded']
    api('saves/delete', {'snap_id': snap['id']})
    assert not local.exists() and remote.read_bytes() == original
    assert sync('download')['downloaded'] == [name] and local.read_bytes() == original
    restored = root / 'restored'
    restore = {'target_project_id': pid, 'snap_id': snap['id'], 'target_dir': str(restored)}
    assert api('saves/restore-preview', restore)['preview']['total_files'] == snap['file_count']
    api('saves/restore', restore)
    assert hashes(restored) == hashes(source)
    print('PASS list, repeat, local deletion, download and restore')

    # Two independent vaults, each with one snapshot missing from the other side.
    other = root / 'second-vault'
    second = api('saves/backup', {'project_id': pid, 'save_dir': str(saves), 'note': '第二次备份'})['backup']
    name2 = second['filename']
    local2 = vault / name2
    remote2 = remote.with_name(name2)
    with interrupt_first_upload(dav_port) as url:
        error = sync('upload', 400, webdav_url=url)
        assert '中断' in error and not remote2.exists() and local2.is_file(), error
    missing = sync('download', save_backup_dir=str(other))
    assert missing['downloaded'] == [name] and (other / name).read_bytes() == original
    api('saves/delete', {'snap_id': snap['id']})
    both = sync()
    assert both['uploaded'] == [f'{pid}/saves/{name2}'] and both['downloaded'] == [name], both
    assert both['local_total'] == both['remote_total'] == 2
    assert remote2.read_bytes() == local2.read_bytes() and local.read_bytes() == original
    assert not list(remote.parent.glob('*.part')) and not list(vault.glob('.dav-*'))
    print('PASS interrupted PUT, retry and simultaneous upload/download')

    # Use a second valid backup for the collision, then put back the original.
    remove_both = {'snap_id': snap['id'], 'sync_delete': True}
    for collision in (remote2.read_bytes(), b'broken namesake'):
        remote.write_bytes(collision)
        for error in (sync(expected=400), api('saves/delete', remove_both, 400)['error']):
            assert '冲突' in error and name in error
        assert local.read_bytes() == original and remote.read_bytes() == collision
    remote.write_bytes(original)
    api('saves/delete', remove_both)
    assert not local.exists() and not remote.exists()
    assert sync()['local_total'] == 1 and not local.exists() and not remote.exists()
    print('PASS conflict and explicit two-sided deletion')

    deleted = api(cloud + 'delete', {'project_id': pid, 'filename': name2})
    assert deleted['result'] == {'deleted': name2}
    assert local2.exists() and not remote2.exists()
    assert sync('upload')['uploaded'] == [f'{pid}/saves/{name2}']
    api('saves/delete', {'snap_id': second['id']})
    complete = remote2.read_bytes()
    remote2.write_bytes(complete[:len(complete) // 2])
    skipped = sync('download')
    assert not skipped['downloaded'] and not local2.exists()
    assert len(skipped['warnings']) == 1 and name2 in skipped['warnings'][0]
    remote2.write_bytes(complete)
    bad_remote = remote2.with_name('zz-云端坏档.zip')  # Listed before the good snapshot.
    bad_local = vault / '本地坏档.zip'
    bad_remote.write_bytes(b'broken remote')
    bad_local.write_bytes(b'broken local')
    third = backup()
    name3 = third['filename']
    mixed = sync()
    assert mixed['uploaded'] == [f'{pid}/saves/{name3}'] and mixed['downloaded'] == [name2]
    assert local2.read_bytes() == complete and remote.with_name(name3).read_bytes() == (vault / name3).read_bytes()
    warnings = mixed['warnings']
    assert len(warnings) == 2 and all(isinstance(w, str) and '请' in w for w in warnings)
    for bad in (bad_remote, bad_local):
        assert any(bad.name in w for w in warnings)
    assert bad_remote.read_bytes() == b'broken remote' and bad_local.read_bytes() == b'broken local'
    assert not (vault / bad_remote.name).exists() and not remote.with_name(bad_local.name).exists()
    repeat = sync()
    assert not repeat['uploaded'] and not repeat['downloaded'] and repeat['warnings'] == warnings
    assert mixed['local_total'] == 2 and mixed['remote_total'] == 3
    print('PASS mixed snapshots: 1 upload, 1 download, 2 warnings, repeat 0/0')
    bad_local.unlink()

    def listed_bad():
        files = api(cloud + 'list', {'project_id': pid})['files']
        return next(item for item in files if item['name'] == bad_remote.name)

    selected = listed_bad()
    assert selected['etag']
    request = {'project_id': pid, 'filename': selected['path'], 'etag': selected['etag']}
    bad_remote.write_bytes(b'changed after confirmation')
    assert '变更' in api(cloud + 'delete', request, 400)['error']
    assert bad_remote.read_bytes() == b'changed after confirmation'
    request['etag'] = listed_bad()['etag']
    assert api(cloud + 'delete', request)['result'] == {'deleted': selected['path']}
    assert not bad_remote.exists()
    print('PASS stale selection preserved, refreshed etag and legacy deletion')
    assert not sync().get('warnings')

    verify_delete_errors(cfg, pid, name2, local2, remote2)
    renamed = remote2.with_name(name2.upper())
    remote2.rename(renamed)
    api('saves/delete', {'snap_id': second['id'], 'sync_delete': True})
    assert not local2.exists() and not renamed.exists()
    local3 = vault / name3
    remote3 = remote.with_name(name3)
    with zipfile.ZipFile(local3) as clean, zipfile.ZipFile(remote3, 'w') as legacy:
        for entry in clean.infolist():
            data = clean.read(entry)
            if entry.filename == 'nexttrans_save_meta.json':
                data = json.dumps({**json.loads(data), 'source_dir': 'legacy/saves'}, indent=2).encode()
            legacy.writestr(entry, data)
    repeat = sync()
    assert not repeat['uploaded'] and not repeat['downloaded']
    api('saves/delete', {'snap_id': third['id'], 'sync_delete': True})
    assert not local3.exists() and not remote3.exists()
    assert not list(vault.glob('.dav-*')) and not list(remote.parent.glob('*.part'))
    print('PASS case-only rename and legacy source_dir deletion')


def verify_delete_errors(cfg, pid, name, local, remote):
    from core.library.cloud_storage import DAVError, make_cloud_backend

    backend = make_cloud_backend(cfg)
    for filename, code, reason in [(name, 412, '变更'), ('missing.zip', 404, '不存在')]:
        try:
            backend.delete(filename, f'{pid}/saves', etag='"stale"')
        except DAVError as exc:
            assert exc.code == code and reason in str(exc) and '重试' in str(exc), exc
        else:
            raise AssertionError(f'Expected DELETE {code}')
        assert local.read_bytes() == remote.read_bytes()
    print('PASS DELETE 412/404, both copies preserved')


def hashes(directory):
    return {p.relative_to(directory): sha256(p.read_bytes()).digest()
            for p in directory.rglob('*') if p.is_file()}


if __name__ == '__main__':
    samples = Path(os.getenv('KOTODECK_REAL_SAMPLES', 'D:/download/KotoDeck测试'))
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else next(samples.glob('renpy-butterfly-soup/*/game/saves'))
    before = hashes(source)
    assert before and __debug__
    password = secrets.token_hex(20)
    with tempfile.TemporaryDirectory(prefix='kd-e1-') as tmp:
        with services(Path(tmp), password) as ports:
            verify(Path(tmp), source, password, *ports)
    assert hashes(source) == before
    print('PASS source unchanged, temporary data and servers cleaned')
