import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).resolve().with_name('import_file.py')
spec = importlib.util.spec_from_file_location('nwc_import_file', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def prop(name, value, cls='IFC'):
    return {'name': name, 'class': cls, 'value': value}


def tree():
    return {
        'id': 1, 'class': 'Model', 'name': 'm', 'properties': [prop('X', 'file-level')],
        'children': [{
            'id': 2, 'class': 'LcIFCProject', 'name': 'Proj', 'properties': [prop('NAME', 'Proj')],
            'children': [{
                'id': 3, 'class': 'LcIFCProduct', 'name': 'Wall type', 'properties': [prop('Fire', 'EI60', 'Pset_WallCommon'), prop('NAME', 'type')],
                'children': [{
                    'id': 4, 'class': 'LcIFCProduct', 'name': 'Wall 1', 'properties': [prop('NAME', 'Wall 1'), prop('Empty', '')],
                    'children': [{'id': 5, 'class': 'LcIFCRepresentationHolder', 'name': 'Body', 'properties': []}],
                }],
            }],
        }],
    }


class PropertyTests(unittest.TestCase):
    def setUp(self):
        self.nodes = module.index_nodes(tree())

    def test_index_links_parents(self):
        self.assertEqual(sorted(self.nodes), [1, 2, 3, 4, 5])
        self.assertEqual(self.nodes[5]['_parent']['id'], 4)

    def test_chain_is_nearest_first_without_model_and_project(self):
        self.assertEqual([n['id'] for n in module.node_chain(self.nodes[5])], [5, 4, 3])

    def test_nearest_value_wins_and_groups_by_class(self):
        psets = module.collect_properties(module.node_chain(self.nodes[5]))
        self.assertEqual(psets['IFC']['NAME'], 'Wall 1')
        self.assertEqual(psets['Pset_WallCommon'], {'Fire': 'EI60'})
        self.assertNotIn('Empty', psets['IFC'])
        self.assertEqual(psets['Navisworks']['Path'], 'Wall type / Wall 1 / Body')

    def test_pset_names(self):
        self.assertEqual(module._pset_name('Pset_WallCommon'), 'Pset_WallCommon')
        self.assertEqual(module._pset_name('IFC'), 'Navisworks IFC')
        self.assertEqual(module._pset_name('Navisworks'), 'Navisworks')

    def test_property_cap(self):
        node = {'id': 9, 'class': 'X', 'name': 'n', 'properties': [prop(f'p{i}', i) for i in range(1000)]}
        psets = module.collect_properties([node])
        self.assertLessEqual(sum(len(v) for k, v in psets.items() if k != 'Navisworks'), module.MAX_PROPERTIES_PER_ELEMENT)


class FileTypeTests(unittest.TestCase):
    def test_env_wins(self):
        with mock.patch.dict(os.environ, {'NWC_FILE_TYPE': 'nwd'}):
            self.assertEqual(module._file_type('/tmp/file', 'File upload: a.nwc'), 'nwd')

    def test_falls_back_to_message(self):
        with mock.patch.dict(os.environ, {'NWC_FILE_TYPE': ''}):
            self.assertEqual(module._file_type('/tmp/file', 'File upload: Tower.NWC'), 'nwc')

    def test_unknown_type_raises(self):
        with mock.patch.dict(os.environ, {'NWC_FILE_TYPE': ''}):
            with self.assertRaises(module.NwcioError):
                module._file_type('/tmp/file', 'File upload: a.rvt')

    def test_display_name(self):
        self.assertEqual(module._display_name('File upload: A B.nwd', '/tmp/file'), 'A B.nwd')
        self.assertEqual(module._display_name(None, '/tmp/file'), 'file')


class RunTests(unittest.TestCase):
    def test_missing_tool_raises(self):
        with mock.patch.object(module, 'NWCIO_DLL', Path('/nope/NwcIO.Cli.dll')):
            with self.assertRaises(module.NwcioError):
                module.run_nwcio('/tmp/file', 'nwc', '/tmp')


if __name__ == '__main__':
    unittest.main()
