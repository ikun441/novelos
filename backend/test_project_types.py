import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend import main


class ProjectTypeWorkflows(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_patch = patch.object(main, 'DATABASE', Path(self.directory.name) / 'test.sqlite3')
        self.database_patch.start()
        self.client = TestClient(main.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.database_patch.stop()
        self.directory.cleanup()

    def create_type(self, fields=None):
        result = self.client.post('/api/project-types', json={
            'name': '推理小说', 'description': '从证据通向真相。',
            'fields': fields or [
                {'key': 'case_name', 'label': '案件名称', 'type': 'string', 'required': True},
                {'key': 'solved', 'label': '已解决', 'type': 'boolean'},
                {'key': 'clue_count', 'label': '证据数', 'type': 'number'},
                {'key': 'tags', 'label': '分类', 'type': 'multi_select', 'options': ['本格', '社会派']},
                {'key': 'date', 'label': '案发日期', 'type': 'date'},
            ]})
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def test_project_type_metadata_roundtrip_and_conflict(self):
        project_type = self.create_type()
        values = {'case_name': '雾港失踪案', 'solved': False, 'clue_count': 2.5, 'tags': ['本格'], 'date': '2026-12-13'}
        result = self.client.post('/api/novels', json={'title': '雾港档案', 'project_type_id': project_type['id'], 'type_revision': 1, 'custom_fields': values})
        self.assertEqual(result.status_code, 201, result.text)
        novel_id = result.json()['id']
        self.assertEqual(result.json()['custom_fields'], values)
        detail = self.client.get(f'/api/novels/{novel_id}').json()
        self.assertEqual(detail['project_type_id'], project_type['id'])
        self.assertEqual(detail['custom_fields'], values)
        values['solved'] = True
        saved = self.client.patch(f'/api/novels/{novel_id}', json={'custom_fields': values, 'type_revision': 1})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()['custom_fields']['solved'])
        update = {'name': '推理小说', 'description': '新的说明', 'fields': project_type['fields'], 'revision': 1}
        changed = self.client.put(f"/api/project-types/{project_type['id']}", json=update)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()['revision'], 2)
        self.assertEqual(self.client.put(f"/api/project-types/{project_type['id']}", json=update).status_code, 409)
        self.assertEqual(self.client.patch(f'/api/novels/{novel_id}', json={'custom_fields': values, 'type_revision': 1}).status_code, 409)
        update['revision'] = 2
        update['fields'] = []
        self.assertEqual(self.client.put(f"/api/project-types/{project_type['id']}", json=update).status_code, 409)

    def test_genre_is_consistent_across_library_edit_and_backup(self):
        result = self.client.post('/api/novels', json={
            'title': '题材与模板', 'genre': ' 都市 ', 'project_type_id': 'type-short', 'type_revision': 1,
        })
        self.assertEqual(result.status_code, 201, result.text)
        novel_id = result.json()['id']
        self.assertEqual(result.json()['genre'], '都市')
        changed = self.client.patch(f'/api/novels/{novel_id}', json={'genre': '古代言情'})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()['genre'], '古代言情')
        self.assertEqual(changed.json()['project_type_id'], 'type-short')
        detail = self.client.get(f'/api/novels/{novel_id}').json()
        library = next(novel for novel in self.client.get('/api/bootstrap').json()['novels'] if novel['id'] == novel_id)
        backup = self.client.get(f'/api/novels/{novel_id}/backup').json()
        self.assertEqual(detail['genre'], library['genre'])
        self.assertEqual(backup['novel']['genre'], library['genre'])
        restored = self.client.post('/api/backups/restore', json=backup)
        self.assertEqual(restored.status_code, 201, restored.text)
        self.assertEqual(self.client.get(f"/api/novels/{restored.json()['id']}").json()['genre'], '古代言情')
        for genre in ['', '   ', '长' * 21]:
            self.assertEqual(self.client.patch(f'/api/novels/{novel_id}', json={'genre': genre}).status_code, 422)
        self.assertEqual(self.client.get(f'/api/novels/{novel_id}').json()['genre'], '古代言情')

    def test_custom_fields_reject_wrong_types_and_unknown_references(self):
        project_type = self.create_type()
        endpoint = '/api/novels'
        for values in [{}, {'case_name': '案名', 'clue_count': True}, {'case_name': '案名', 'clue_count': int('9' * 1000)}, {'case_name': '案名', 'date': '2026-02-30'}, {'case_name': '案名', 'tags': ['武侠']}, {'case_name': '案名', 'tags': [{}]}, {'case_name': '案名', 'unknown': 'invalid'}]:
            self.assertEqual(self.client.post(endpoint, json={'title': '测试', 'project_type_id': project_type['id'], 'custom_fields': values}).status_code, 422)
        self.assertEqual(self.client.post(endpoint, json={'title': '测试', 'custom_fields': {'case_name': '案名'}}).status_code, 422)
        for fields in [
            [{'key': 'stage', 'label': '阶段', 'type': 'select'}],
            [{'key': 'bad-key', 'label': '阶段', 'type': 'string'}],
            [{'key': 'stage', 'label': '阶段', 'type': 'unsupported'}],
            [{'key': 'stage', 'label': '阶段', 'type': 'string'}, {'key': 'stage', 'label': '阶段二', 'type': 'number'}],
        ]:
            self.assertEqual(self.client.post('/api/project-types', json={'name': '非法类型', 'fields': fields}).status_code, 422)

    def test_archiving_is_reversible_and_preserves_existing_projects(self):
        project_type = self.create_type()
        payload = {'title': '雾港', 'project_type_id': project_type['id'], 'custom_fields': {'case_name': '案名'}}
        novel = self.client.post('/api/novels', json=payload).json()
        path = f"/api/project-types/{project_type['id']}"
        self.assertEqual(self.client.patch(path, json={'archived': True, 'revision': 1}).status_code, 200)
        self.assertFalse(any(item['id'] == project_type['id'] for item in self.client.get('/api/project-types').json()))
        self.assertEqual(self.client.post('/api/novels', json=payload).status_code, 422)
        existing = self.client.get(f"/api/novels/{novel['id']}").json()
        self.assertEqual(existing['custom_fields'], {'case_name': '案名'})
        self.assertEqual(self.client.patch(path, json={'archived': False, 'revision': 2}).status_code, 200)
        self.assertEqual(self.client.post('/api/novels', json=payload).status_code, 201)

    def test_relation_field_uses_existing_project_ids(self):
        project_type = self.create_type([{'key': 'source', 'label': '关联作品', 'type': 'relation', 'required': True}])
        payload = {'title': '关联测试', 'project_type_id': project_type['id'], 'custom_fields': {'source': 'missing'}}
        self.assertEqual(self.client.post('/api/novels', json=payload).status_code, 422)
        payload['custom_fields']['source'] = 'novel-moon'
        self.assertEqual(self.client.post('/api/novels', json=payload).status_code, 201)
        self.assertTrue(any(item['id'] == 'novel-moon' for item in self.client.get('/api/project-types/references').json()))


if __name__ == '__main__':
    unittest.main()
