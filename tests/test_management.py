# SPDX-License-Identifier: GPL-2.0-or-later
import argparse
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


class Management(unittest.TestCase):
    def test_joomla_postgresql_preview_with_optional_composer(self):
        installer = Path(server.__file__).with_name('install.sh')
        command = ['bash', installer, 'example.test', '--db', 'postgresql', '--dry-run']
        invalid = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn('WordPress requires', invalid.stderr)
        plan = json.loads(subprocess.check_output(command + ['--app', 'joomla', '--with-composer']))
        self.assertEqual(plan['db'], 'postgresql')
        self.assertEqual(plan['joomla']['domain'], 'example.test')
        self.assertTrue({'postgresql', 'php-pgsql', 'composer'} <= set(plan['packages']))

    def test_postgresql_addon_preserves_the_existing_site_engine(self):
        args = argparse.Namespace(database='postgresql')
        settings = {'db': 'mysql', 'postgresql': True, 'sites': {'old.test': {}}}
        self.assertEqual(server.site_database(settings, args, 'new.test', 'joomla'), 'postgresql')
        with self.assertRaisesRegex(ValueError, 'migration'):
            server.site_database(settings, args, 'old.test', 'joomla')
        with self.assertRaisesRegex(ValueError, 'WordPress requires'):
            server.site_database(settings, args, 'new.test', 'wordpress')

    def test_postgresql_credentials_are_passed_privately(self):
        with patch.object(server, 'run_with_password') as execute:
            server.create_site_database('postgresql', 'ozd_' + 'a' * 16, 'b' * 48)
        self.assertNotIn('b' * 48, ' '.join(execute.call_args.args))
        self.assertIn('b' * 48, execute.call_args.kwargs['data'])
        self.assertIn('CREATE DATABASE %I OWNER %I', execute.call_args.kwargs['data'])
        self.assertEqual(execute.call_args.kwargs['user'], 'postgres')

    def test_interactive_settings_can_all_be_skipped(self):
        args = argparse.Namespace(configure=True, title=None, description=None, timezone=None)
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value=''):
            server.prompt_site_settings(args)
        self.assertEqual(server.setting_values(args), {})

    def test_native_cms_cli_runs_in_site_directory_as_site_user(self):
        args = argparse.Namespace(cmd='joomla', domain='example.test',
                                  arguments=['extension:list', '--type=template'])
        with patch.multiple(server, state=Mock(), cms_runtime=Mock(return_value=(
                'joomla', ('php8.4', 'joomla.php'), Path('/site/public'), 'site-user')), run=Mock()):
            server.cms_cli(args)
            server.run.assert_called_once_with('php8.4', 'joomla.php', 'extension:list', '--type=template',
                                               user='site-user', cwd=Path('/site/public'))

    def test_wordpress_setting_values_are_kept_out_of_option_flags(self):
        with patch.multiple(server, cms_runtime=Mock(return_value=(
                'wordpress', ('wp',), Path('/site/public'), 'site-user')), run=Mock()):
            server.general_settings({}, 'example.test', {'title': '--a title'})
            server.run.assert_called_once_with('wp', 'option', 'update', 'blogname',
                                               data='--a title', user='site-user', cwd=Path('/site/public'))

    def test_proxy_reload_validates_both_configurations_before_reload(self):
        args = argparse.Namespace(action='reload', component='web')
        with patch.multiple(server, state=Mock(return_value={'web':'proxy', 'php':'8.3'}), run=Mock()):
            server.service_operation(args)
            self.assertEqual(server.run.call_args_list, [
                call('apache2ctl', 'configtest'), call('nginx', '-t'),
                call('systemctl', 'reload', 'apache2', 'nginx'),
            ])


if __name__ == '__main__':
    unittest.main()
