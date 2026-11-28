# SPDX-License-Identifier: GPL-2.0-or-later
import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server

PROJECT = Path(__file__).resolve().parents[1]


class CommandLine(unittest.TestCase):
    def launch(self, *args):
        return subprocess.run(['bash', 'install.sh', *args], cwd=PROJECT,
                              capture_output=True, text=True, check=False)

    def test_rootless_preview_through_installer(self):
        result = self.launch('--config', 'config.example.json', '--web', 'proxy',
                             '--db', 'mariadb', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan['web'], 'proxy')
        self.assertEqual(plan['db'], 'mariadb')
        self.assertFalse(plan['changes_applied'])
        self.assertFalse(plan['preflight_run'])
        self.assertIn('mariadb-server', plan['packages'])
        self.assertIn('nginx', plan['packages'])
        self.assertIn('apache2', plan['packages'])

    def test_rejects_invalid_ssh_port(self):
        result = self.launch('--dry-run', '--ssh-port', '65536')
        self.assertEqual(result.returncode, 1)
        self.assertIn('65535', result.stderr)

    def test_rejects_invalid_checksum(self):
        result = self.launch('--dry-run', '--wp-cli-sha256', 'not-a-digest')
        self.assertEqual(result.returncode, 1)
        self.assertIn('SHA-256', result.stderr)

    def test_rejects_unknown_profile_json_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory, 'config.json')
            config.write_text('{"unknown":true}')
            result = self.launch('--dry-run', '--config', str(config))
        self.assertEqual(result.returncode, 1)
        self.assertIn('Unknown installation settings', result.stderr)

    def test_dry_run_does_not_touch_state_or_invoke_system(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory, 'not-created')
            with patch.object(server, 'ROOT', state), patch.object(server, 'run') as run:
                with patch.object(sys, 'argv', ['ozd-server', 'install', '--dry-run']):
                    with redirect_stdout(StringIO()):
                        server.main()
            run.assert_not_called()
            self.assertFalse(state.exists())


class Configuration(unittest.TestCase):
    def test_existing_mode_is_corrected_when_content_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'state')
            path.write_text('secret')
            path.chmod(0o644)
            server.write(path, 'secret', 0o600)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_refuses_to_write_through_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, 'target')
            target.write_text('original')
            link = Path(directory, 'link')
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                server.write(link, 'different')
            self.assertEqual(target.read_text(), 'original')

    def test_failed_validation_rolls_back_every_staged_file(self):
        with tempfile.TemporaryDirectory() as directory:
            existing = Path(directory, 'old.conf')
            created = Path(directory, 'new.conf')
            server.write(existing, 'old', 0o640)
            with patch.object(server, 'run', side_effect=[None, subprocess.CalledProcessError(1, 'test')]) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    with server.config_transaction() as stage:
                        stage(existing, 'edited', ['check', 'a'], 'a')
                        stage(created, 'new', ['check', 'b'], 'b')
            self.assertEqual(existing.read_text(), 'old')
            self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o640)
            self.assertFalse(created.exists())
            self.assertEqual([entry.args for entry in run.call_args_list],
                             [('check', 'a'), ('check', 'b')])

    def test_reload_failure_restores_configs_before_reloading_originals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'server.conf')
            server.write(path, 'old')
            observed = []
            def run(*cmd):
                if cmd[0] == 'systemctl':
                    observed.append(path.read_text())
                    if len(observed) == 1:
                        raise subprocess.CalledProcessError(1, cmd)
            with patch.object(server, 'run', side_effect=run):
                with self.assertRaises(subprocess.CalledProcessError):
                    server.config(path, 'new', ['check'], 'web')
            self.assertEqual(observed, ['new', 'old'])

    def test_proxy_has_local_apache_and_dedicated_acme_root(self):
        settings = {'web': 'proxy', 'sites': {'example.test': {'user': 'ozd_test', 'ssl': False}}}
        configs = {}
        server.render_configs(settings, 'example.test',
                              lambda path, content, check, service: configs.update({service: content}))
        self.assertIn('<VirtualHost 127.0.0.1:8080>', configs['apache2'])
        self.assertIn(str(server.ACME_ROOT), configs['apache2'])
        self.assertIn(str(server.ACME_ROOT), configs['nginx'])
        self.assertIn('location = /wp-config.php', configs['nginx'])


class Status(unittest.TestCase):
    def settings(self):
        return {'ready': True, 'web': 'proxy', 'db': 'mariadb', 'php': '8.3',
                'sites': {'example.test': {'password': 'do-not-show'}}, 'stage': 'complete'}

    def report(self, results, settings=None):
        out = StringIO()
        with redirect_stdout(out), patch.object(server, 'state', return_value=settings or self.settings()):
            with patch.object(server.subprocess, 'run', side_effect=results):
                code = server.status(None)
        self.assertNotIn('do-not-show', out.getvalue())
        return code, json.loads(out.getvalue())

    def test_tracks_all_expected_services(self):
        def active(cmd, **_):
            return subprocess.CompletedProcess(cmd, 0, 'active\n')
        code, report = self.report(active)
        self.assertEqual(code, 0)
        self.assertTrue(report['services_healthy'])
        self.assertEqual(set(report['services']), {'apache2', 'nginx', 'mariadb',
                         'named', 'fail2ban', 'certbot.timer', 'php8.3-fpm'})

    def test_failed_service_returns_nonzero(self):
        def failed(cmd, **_):
            return subprocess.CompletedProcess(cmd, 3, 'failed\n')
        code, report = self.report(failed)
        self.assertEqual(code, 1)
        self.assertEqual(report['services']['nginx'], 'failed')

    def test_partial_install_is_visible(self):
        settings = self.settings()
        settings.update(ready=False, stage='packages')
        code, report = self.report(lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, 'active\n'),
                                   settings)
        self.assertEqual(code, 1)
        self.assertEqual(report['stage'], 'packages')


class Backup(unittest.TestCase):
    def attempt(self, fail=False):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'sites' / 'example.test' / 'public').mkdir(parents=True)
            (path / 'state').mkdir()
            settings = {'db': 'mariadb', 'sites': {'example.test': {'user': 'ozd_test'}}}
            calls = []
            def run(cmd, stdout, check):
                calls.append(cmd)
                stdout.write(b'test\n')
                if fail and cmd[0] == 'runuser':
                    raise subprocess.CalledProcessError(1, cmd)
            with patch.object(server, 'ROOT', path / 'state'):
                with patch.object(server, 'SITE_ROOT', path / 'sites'):
                    with patch.object(server.subprocess, 'run', side_effect=run):
                        if fail:
                            with self.assertRaises(subprocess.CalledProcessError):
                                server.backup_site(settings, 'example.test')
                            self.assertEqual(list((path / 'state' / 'backups').iterdir()), [])
                            return
                        output = StringIO()
                        with redirect_stdout(output):
                            server.backup_site(settings, 'example.test')
            backup = Path(output.getvalue().strip())
            self.assertTrue(backup.is_dir())
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((backup / 'database.sql').stat().st_mode), 0o600)
            self.assertEqual((backup / 'site.tar.gz').read_bytes(), b'test\n')
            self.assertEqual(json.loads((backup / 'manifest.json').read_text())['domain'], 'example.test')
            self.assertEqual(calls[0][0], 'mariadb-dump')
            self.assertEqual(calls[1][:4], ['runuser', '-u', 'ozd_test', '--'])

    def test_backup_publishes_all_files_private(self):
        self.attempt()

    def test_backup_failure_does_not_publish_partial_files(self):
        self.attempt(fail=True)

    def test_backup_all_returns_failure_but_continues(self):
        settings = {'sites': {'a.example.test': {}, 'b.example.test': {}}}
        with patch.object(server, 'state', return_value=settings), patch.object(
             server, 'backup_site', side_effect=[OSError('failure'), None]) as build:
            with redirect_stderr(StringIO()):
                self.assertEqual(server.backup(argparse.Namespace(domain=None, all=True)), 1)
        self.assertEqual([call.args[1] for call in build.call_args_list],
                         ['a.example.test', 'b.example.test'])


if __name__ == '__main__':
    unittest.main()
