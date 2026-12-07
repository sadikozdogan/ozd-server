# SPDX-License-Identifier: GPL-2.0-or-later
import argparse
from contextlib import contextmanager, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


def site_state(web='nginx', ssl=False):
    return {'web': web, 'db': 'mysql', 'php': '8.4', 'sites': {
        'example.test': {'user': 'ozd_test', 'ssl': ssl}
    }}


class Certificate(unittest.TestCase):
    def test_http_only_alias_during_validation_and_tls_alias_after_success(self):
        for profile in ('nginx', 'apache', 'proxy'):
            with self.subTest(profile=profile):
                settings = site_state(profile, ssl=True)
                aliases = {}
                checker = lambda _path, config, _check, service: aliases.update({service: config})
                proxy = profile == 'proxy'
                active = 'apache2' if profile == 'apache' else 'nginx'

                server.render_configs(settings, 'example.test', checker, pending_www=True)
                self.assertEqual(aliases[active].count('www.example.test'), 1)
                settings['sites']['example.test']['www'] = True
                server.render_configs(settings, 'example.test', checker)
                self.assertEqual(aliases[active].count('www.example.test'), 2)
                if proxy:
                    self.assertIn('ServerAlias www.example.test', aliases['apache2'])

    def test_certbot_expands_same_lineage_and_retains_www_on_later_calls(self):
        args = argparse.Namespace(domain='example.test', email='a@example.test', www=True)
        settings = site_state(ssl=True)
        with tempfile.TemporaryDirectory() as temp, patch.multiple(
                server, ACME_ROOT=Path(temp) / 'acme', SITE_ROOT=Path(temp) / 'sites',
                state=Mock(return_value=settings), render=Mock(), run=Mock(), save=Mock()):
            server.ssl(args)
            cmd = server.run.call_args.args
            self.assertIn('--expand', cmd)
            self.assertEqual(cmd[cmd.index('--cert-name') + 1], 'example.test')
            self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == '-d'],
                             ['example.test', 'www.example.test'])
            self.assertTrue(settings['sites']['example.test']['www'])
            self.assertEqual(server.render.call_args_list[0].kwargs, {'pending_www': True})

            args.www = None
            server.ssl(args)
            cmd = server.run.call_args.args
            self.assertIn('www.example.test', cmd)
            self.assertNotIn('--expand', cmd)

    def test_certificate_updates_both_wordpress_urls_to_requested_hostname(self):
        for www, host in ((True, 'www.example.test'), (False, 'example.test')):
            with self.subTest(www=www), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                web = root / 'example.test/public'
                web.mkdir(parents=True)
                (web / 'wp-config.php').touch()
                args = argparse.Namespace(domain='example.test', email='a@example.test', www=www)
                settings = site_state()
                with patch.multiple(server, ACME_ROOT=root / 'acme', SITE_ROOT=root,
                                    state=Mock(return_value=settings), render=Mock(), run=Mock(),
                                    save=Mock(), wp_cli=Mock(return_value=('wp',))):
                    server.ssl(args)
                    self.assertEqual(settings['sites']['example.test']['canonical_host'], host)
                    self.assertEqual(settings['sites']['example.test']['stage'], 'https-ready')
                    self.assertEqual(server.run.call_args_list[-2:], [
                        call('wp', 'option', 'update', 'home', 'https://' + host, user='ozd_test'),
                        call('wp', 'option', 'update', 'siteurl', 'https://' + host, user='ozd_test'),
                    ])

    def test_failed_certbot_restores_old_alias_state(self):
        args = argparse.Namespace(domain='example.test', email='a@example.test', www=True)
        settings = site_state(ssl=True)
        with tempfile.TemporaryDirectory() as temp, patch.multiple(
                server, ACME_ROOT=Path(temp), state=Mock(return_value=settings),
                render=Mock(), run=Mock(side_effect=subprocess.CalledProcessError(1, 'certbot')),
                save=Mock()):
            with self.assertRaises(subprocess.CalledProcessError):
                server.ssl(args)
            server.save.assert_not_called()
            server.render.assert_called_with(settings, 'example.test')
            self.assertNotIn('www', settings['sites']['example.test'])

    def test_refuses_to_reuse_separately_managed_www(self):
        args = argparse.Namespace(domain='example.test', email='a@example.test', www=True)
        settings = site_state()
        settings['sites']['www.example.test'] = {}
        with patch.object(server, 'state', return_value=settings), patch.object(server, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'separate site'):
                server.ssl(args)
            run.assert_not_called()


class CombinedInstallation(unittest.TestCase):
    def test_installer_plan_has_default_www_and_no_www(self):
        installer = Path(server.__file__).with_name('install.sh')
        for switches, expected in (([], 'www.example.test'), (['--no-www'], 'example.test')):
            result = subprocess.run(['bash', installer, 'example.test', *switches, '--dry-run'],
                                    check=True, capture_output=True, text=True)
            plan = json.loads(result.stdout)
            self.assertEqual(plan['wordpress']['canonical_host'], expected)
            self.assertTrue(plan['wordpress']['https'])
            self.assertTrue(plan['wordpress']['external_dns_required'])

    def test_joomla_preview_has_its_own_plan(self):
        installer = Path(server.__file__).with_name('install.sh')
        result = subprocess.run(['bash', installer, 'example.test', '--app', 'joomla', '--no-www', '--dry-run'],
                                check=True, capture_output=True, text=True)
        plan = json.loads(result.stdout)
        self.assertNotIn('wordpress', plan)
        self.assertEqual(plan['joomla']['canonical_host'], 'example.test')
        self.assertTrue(plan['joomla']['https'])

    def test_combined_joomla_setup_selects_only_joomla(self):
        args = argparse.Namespace(domain='example.test', www=True, app='joomla',
                                  admin=None, email='admin@example.test', unattended=True)
        steps = Mock()
        steps.inspect_host.return_value = {'ready': False}
        with patch.multiple(server, inspect_host=steps.inspect_host, install=steps.install,
                            joomla=steps.joomla, wordpress=steps.wordpress):
            with redirect_stdout(StringIO()) as out:
                server.install_project(args)

        self.assertEqual(steps.mock_calls, [call.inspect_host(args), call.install(args), call.joomla(args)])
        self.assertEqual(args.admin, 'siteadmin')
        self.assertTrue(args.ssl)
        self.assertIn('https://www.example.test/administrator/', out.getvalue())

    def test_interactive_identity_before_install_and_https_afterward(self):
        args = argparse.Namespace(domain='example.test', www=True, admin=None, email=None,
                                  unattended=False)
        steps = Mock()
        steps.inspect_host.return_value = {'ready': False}
        with patch.multiple(server, inspect_host=steps.inspect_host, install=steps.install,
                            wordpress=steps.wordpress), patch('sys.stdin.isatty', return_value=True), patch(
                'builtins.input', side_effect=['project-admin', 'admin@example.test']) as prompt:
            with redirect_stdout(StringIO()) as out:
                server.install_project(args)

        self.assertEqual(steps.mock_calls, [call.inspect_host(args), call.install(args), call.wordpress(args)])
        self.assertEqual(prompt.call_count, 2)
        self.assertEqual(args.admin, 'project-admin')
        self.assertEqual(args.email, 'admin@example.test')
        self.assertTrue(args.ssl)
        self.assertIn('https://www.example.test/wp-admin/', out.getvalue())

    def test_retry_on_a_ready_host_skips_apt(self):
        args = argparse.Namespace(domain='example.test', www=False, admin='siteadmin',
                                  email='admin@example.test', unattended=True)
        with patch.multiple(server, inspect_host=Mock(return_value={'ready': True}),
                            install=Mock(), wordpress=Mock()):
            with redirect_stdout(StringIO()) as out:
                server.install_project(args)
            server.install.assert_not_called()
            server.wordpress.assert_called_once_with(args)
        self.assertIn('https://example.test/wp-admin/', out.getvalue())

    def test_getpass_never_falls_back_to_echo(self):
        def fallback(_prompt):
            warnings.warn('echo is unavailable', server.getpass.GetPassWarning)
            raise AssertionError('password input would be echoed')
        with tempfile.TemporaryDirectory() as temp, patch.object(server.getpass, 'getpass', side_effect=fallback):
            with self.assertRaisesRegex(ValueError, 'hidden input'):
                server.wordpress_password(argparse.Namespace(unattended=False), Path(temp) / 'password')

    def test_typed_password_is_used_without_a_plaintext_file(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(server.getpass, 'getpass',
                                                                 return_value='synthetic-test-password'):
            password_file = Path(temp) / 'password'
            value = server.wordpress_password(argparse.Namespace(unattended=False), password_file)
            self.assertEqual(value, 'synthetic-test-password')
            self.assertFalse(password_file.exists())

    def test_child_stdout_and_stderr_are_hidden_when_secret_command_fails(self):
        source_root = str(Path(server.__file__).resolve().parent)
        program = """
import sys
import server
try:
    server.run_with_password(sys.executable, '-c',
        'import sys; secret = sys.stdin.read(); print(secret); print(secret, file=sys.stderr); sys.exit(9)',
        operation='Test operation', data='synthetic-test-password')
except ValueError as error:
    print(error)
"""
        result = subprocess.run([sys.executable, '-c', program], cwd=source_root,
                                check=True, capture_output=True, text=True)
        self.assertNotIn('synthetic-test-password', result.stdout + result.stderr)
        self.assertIn('Test operation failed (exit 9)', result.stdout)


class JoomlaInstallation(unittest.TestCase):
    def test_joomla_cannot_take_over_an_existing_wordpress_site(self):
        settings = site_state()
        with tempfile.TemporaryDirectory() as temp:
            site_root = Path(temp)
            web = site_root / 'example.test/public'
            web.mkdir(parents=True)
            (web / 'wp-config.php').touch()
            with patch.multiple(server, SITE_ROOT=site_root, state=Mock(return_value=settings), save=Mock()):
                with self.assertRaisesRegex(ValueError, 'already contains site files'):
                    server.site(argparse.Namespace(domain='example.test'), application='joomla')
                server.save.assert_not_called()

    def test_joomla_passwords_are_given_only_on_stdin(self):
        args = argparse.Namespace(domain='example.test', title='Example Joomla',
                                  admin='siteadmin', email='admin@example.test', unattended=True)
        with tempfile.TemporaryDirectory() as temp, patch.multiple(
                server, ROOT=Path(temp), run_with_password=Mock(),
                admin_password=Mock(return_value='synthetic-admin-password')):
            server.install_joomla_cms(args, Path(temp), {'user': 'ozd_test', 'password': 'synthetic-database-password'}, '8.4')
            process = server.run_with_password.call_args
        arguments = json.loads(process.kwargs['data'])
        self.assertIn('--db-pass=synthetic-database-password', arguments)
        self.assertIn('--admin-password=synthetic-admin-password', arguments)
        self.assertNotIn('synthetic-', ' '.join(process.args))
        self.assertEqual(process.kwargs['user'], 'ozd_test')

    def test_joomla_vhosts_use_https_and_keep_the_acme_location(self):
        for web in ('nginx', 'apache', 'proxy'):
            with self.subTest(web=web):
                settings = site_state(ssl=True)
                settings['web'] = web
                settings['sites']['example.test'].update(application='joomla', www=True,
                                                         canonical_host='www.example.test')
                stage = Mock()
                server.render_configs(settings, 'example.test', stage)
                rendered = '\n'.join(item.args[1] for item in stage.call_args_list)
                self.assertIn('configuration.php', rendered)
                self.assertIn('/.well-known/acme-challenge/', rendered)
                self.assertIn('https://www.example.test', rendered)


class RuntimeOperations(unittest.TestCase):
    def test_all_explicit_php_branches_use_versioned_packages(self):
        installer = Path(server.__file__).with_name('install.sh')
        for branch in server.PHP_VERSIONS:
            with self.subTest(branch=branch):
                result = subprocess.run(['bash', installer, '--php', branch, '--dry-run'],
                                        check=True, capture_output=True, text=True)
                packages = json.loads(result.stdout)['packages']
                self.assertIn(f'php{branch}-fpm', packages)
                self.assertIn(f'php{branch}-mysql', packages)
                self.assertNotIn('php-cli', packages)

    def test_third_party_php_source_requires_opt_in(self):
        with patch.multiple(server, package_candidate=Mock(return_value=False),
                            apt=Mock(), run=Mock(), write=Mock()):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                server.prepare_php_packages(argparse.Namespace(php_sury=False), '8.4', 'noble')
            server.apt.assert_not_called()
            server.write.assert_not_called()

    def test_third_party_php_source_uses_suite_and_dedicated_keyring(self):
        with patch.multiple(server, package_candidate=Mock(side_effect=[False, True]),
                            apt=Mock(), run=Mock(), write=Mock(), apt_update=Mock()):
            server.prepare_php_packages(argparse.Namespace(php_sury=True), '8.4', 'noble')
            source = server.write.call_args.args[1]
            self.assertIn('Suites: noble\n', source)
            self.assertIn('URIs: https://packages.sury.org/php/\n', source)
            self.assertIn('Signed-By: /usr/share/keyrings/debsuryorg-archive-keyring.gpg\n', source)
            server.apt_update.assert_called_once()

    def test_extension_menu_allows_multiple_numbers_and_names(self):
        available = {'redis': 'php8.4-redis', 'soap': 'php8.4-soap'}
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='2, redis 2'):
            with redirect_stdout(StringIO()):
                self.assertEqual(server.select_extensions(available, []),
                                 ['php8.4-soap', 'php8.4-redis'])
        with self.assertRaisesRegex(ValueError, 'Unavailable'):
            server.select_extensions(available, ['../../invalid'])

    def test_fpm_changes_saved_after_validation(self):
        settings = site_state()
        args = argparse.Namespace(domain='example.test', max_children=12,
                                  idle_seconds=None, max_requests=250)
        stage = Mock()

        @contextmanager
        def transaction():
            yield stage

        with patch.multiple(server, state=Mock(return_value=settings),
                            save=Mock(), config_transaction=transaction):
            server.configure_fpm(args)
            server.save.assert_called_once()
        content = stage.call_args.args[1]
        self.assertEqual(stage.call_args.args[2:], (['/usr/sbin/php-fpm8.4', '-t'], 'php8.4-fpm'))
        self.assertIn('pm.max_children = 12\n', content)
        self.assertIn('pm.process_idle_timeout = 10s\n', content)
        self.assertIn('pm.max_requests = 250\n', content)

    def test_extension_install_checks_the_binary_and_reloads_the_service(self):
        args = argparse.Namespace(action='install', extensions=['redis'])
        with patch.multiple(server, state=Mock(return_value=site_state()),
                            apt_update=Mock(), package_candidate=Mock(return_value=True),
                            apt=Mock(), run=Mock()):
            server.php_extensions(args)
            server.apt.assert_called_once_with('install', '-y', '--no-remove', 'php8.4-redis')
            self.assertEqual([call.args for call in server.run.call_args_list], [
                ('/usr/sbin/php-fpm8.4', '-t'),
                ('systemctl', 'reload', 'php8.4-fpm'),
            ])

    def test_ubuntu_update_preview_and_apply(self):
        with patch.multiple(server, apt_update=Mock(), apt=Mock(), status=Mock(return_value=0)):
            with redirect_stdout(StringIO()):
                server.system_upgrade(argparse.Namespace(apply=False))
            server.apt.assert_called_once_with('-s', '--with-new-pkgs', '--no-remove', 'upgrade')
            server.apt_update.assert_not_called()

            self.assertEqual(server.system_upgrade(argparse.Namespace(apply=True)), 0)
            server.apt.assert_called_with('-y', '--with-new-pkgs', '--no-remove', 'upgrade')
            server.apt_update.assert_called_once()
            server.status.assert_called_once()

    def test_python_requirements_use_the_site_identity_and_venv(self):
        args = argparse.Namespace(domain='example.test', requirements=None)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / 'example.test'
            home.mkdir()
            venv = home / '.venv'
            venv.mkdir()
            requirements = root / 'requirements.txt'
            requirements.write_text('')
            args.requirements = str(requirements)
            account = argparse.Namespace(pw_uid=home.stat().st_uid, pw_gid=home.stat().st_gid)
            real_stat = Path.stat

            def path_stat(path, **kwargs):
                result = real_stat(path, **kwargs)
                if path == home:
                    return argparse.Namespace(st_mode=result.st_mode, st_uid=0)
                return result

            with patch.object(Path, 'stat', path_stat), patch.object(
                    server.pwd, 'getpwnam', return_value=account), patch.multiple(
                        server, SITE_ROOT=root, state=Mock(return_value=site_state()),
                        apt_update=Mock(), apt=Mock(), run=Mock()), patch.object(server.os, 'chown'):
                with redirect_stdout(StringIO()):
                    server.python_install(args)
                calls = server.run.call_args_list
                self.assertTrue(all(call.kwargs['user'] == 'ozd_test' for call in calls))
                self.assertEqual(calls[1].args[0], venv / 'bin' / 'python')
                self.assertEqual(calls[1].args[-2:], ('-r', requirements))
                self.assertEqual(calls[2].args[-1], 'check')
