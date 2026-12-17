import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from specklepy.objects.data_objects import DataObject
from specklepy.objects.models.collections.collection import Collection


MODULE_PATH = Path(__file__).resolve().with_name('import_file.py')
spec = importlib.util.spec_from_file_location('rvt_import_file', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def completed(returncode=0, stdout='', stderr=''):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


INFO = {'status': 'ok', 'fileName': 'Tower.rvt', 'revitVersion': '2025', 'username\x00': 'x'}
REPORT = {
    'status': 'complete',
    'elements': {'inTable': 10, 'decoded': 10},
    'export': {
        'exported': 4,
        'considered': 10,
        'exportedFraction': 0.4,
        'geometry': {'exact': 4},
        'skippedByClass': [{'class': 'OST_Sheets', 'reason': 'x', 'count': 6, 'examples': [1]}],
    },
}


class ReadFileInfoTests(unittest.TestCase):
    def test_parses_the_json_document(self):
        with mock.patch.object(module, '_run_rvtio', return_value=completed(stdout=json.dumps(INFO))) as run:
            info = module.read_file_info('/tmp/file')
        self.assertEqual(info['revitVersion'], '2025')
        self.assertEqual(run.call_args.args[0][:2], ['info', '/tmp/file'])
        self.assertIn('--redact', run.call_args.args[0])

    def test_a_folder_style_list_takes_its_first_row(self):
        with mock.patch.object(module, '_run_rvtio', return_value=completed(stdout=json.dumps([INFO]))):
            self.assertEqual(module.read_file_info('/tmp/file')['fileName'], 'Tower.rvt')

    def test_unreadable_file_raises(self):
        bad = json.dumps({'status': 'error', 'error': 'not a Revit file'})
        with mock.patch.object(module, '_run_rvtio', return_value=completed(stdout=bad)):
            with self.assertRaises(module.RvtioError):
                module.read_file_info('/tmp/file')

    def test_nonzero_exit_raises(self):
        with mock.patch.object(module, '_run_rvtio', return_value=completed(2, stderr='cut file')):
            with self.assertRaisesRegex(module.RvtioError, 'cut file'):
                module.read_file_info('/tmp/file')


class WriteIfcTests(unittest.TestCase):
    def test_returns_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            ifc, report = Path(tmp, 'm.ifc'), Path(tmp, 'r.json')

            def fake(args):
                ifc.write_text('ISO-10303-21;')
                report.write_text(json.dumps(REPORT))
                return completed()

            with mock.patch.object(module, '_run_rvtio', side_effect=fake) as run:
                result = module.write_ifc('/tmp/file', str(ifc), str(report))
        self.assertEqual(result['status'], 'complete')
        args = run.call_args.args[0]
        self.assertIn('--allow-partial', args)
        self.assertEqual(args[args.index('--ifc-schema') + 1], 'ifc4')

    def test_failed_run_raises_with_its_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(module, '_run_rvtio', return_value=completed(4, stderr='decoder failed')):
                with self.assertRaisesRegex(module.RvtioError, 'decoder failed'):
                    module.write_ifc('/tmp/file', str(Path(tmp, 'm.ifc')), str(Path(tmp, 'r.json')))

    def test_missing_rvtio_is_an_error(self):
        with mock.patch.object(module, 'RVTIO_DLL', Path('/does/not/exist.dll')):
            with self.assertRaises(module.RvtioError):
                module._run_rvtio(['info', 'x'])


class ObjectTests(unittest.TestCase):
    def test_report_summary_drops_example_ids(self):
        summary = module._report_summary(REPORT)
        self.assertEqual(summary['exportedElements'], 4)
        self.assertEqual(summary['skippedByClass'], [{'class': 'OST_Sheets', 'reason': 'x', 'count': 6}])

    def test_file_info_object_carries_info_and_report(self):
        obj = module._file_info_object('/tmp/Tower.rvt', INFO, REPORT)
        self.assertIsInstance(obj, DataObject)
        self.assertEqual(obj.name, 'Tower.rvt')
        self.assertEqual(obj.properties['importer'], 'RvtIO')
        self.assertEqual(obj.properties['export']['status'], 'complete')
        self.assertNotIn('username\x00', obj.properties['fileInfo'])

    def test_metadata_fallback_is_a_collection_with_the_file_object(self):
        root = module.convert_rvt_metadata('/tmp/Tower.rvt', INFO)
        self.assertIsInstance(root, Collection)
        self.assertEqual(root.name, 'Tower.rvt')
        self.assertEqual(len(root.elements), 1)
        self.assertNotIn('export', root.elements[0].properties)


class ImportFallbackTests(unittest.TestCase):
    def test_geometry_failure_falls_back_to_metadata(self):
        sent = {}
        with mock.patch.object(module, 'read_file_info', return_value=INFO), \
             mock.patch.object(module, 'convert_rvt_geometry', side_effect=module.RvtioError('boom')), \
             mock.patch.object(module, 'SpeckleClient') as client_cls, \
             mock.patch.object(module, 'ServerTransport'), \
             mock.patch.dict('os.environ', {'USER_TOKEN': 't'}), \
             mock.patch.object(module.operations, 'send', side_effect=lambda base, **kw: sent.setdefault('base', base) and 'oid'):
            client_cls.return_value.model.get.return_value.id = 'model-id'
            module.import_rvt('/tmp/file', 'p', 'm', 'uploads', '')
        self.assertIsInstance(sent['base'], Collection)


if __name__ == '__main__':
    unittest.main()
