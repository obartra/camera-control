import unittest
from datetime import datetime, timezone, timedelta
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location('retention', Path(__file__).parents[1]/'scripts/maintenance/retention.py')
retention = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retention)
run = retention.run


class FakeS3:
    def __init__(self, pages, fail=False):
        self.pages, self.deleted, self.fail = pages, [], fail

    def get_paginator(self, name):
        if name == 'list_object_versions': return self
        class Empty:
            def paginate(self, **kwargs): return []
        return Empty()

    def paginate(self, **kwargs):
        assert kwargs == {'Bucket': 'reolink-video-test', 'Prefix': 'camera/'}
        return self.pages

    def delete_object(self, **kwargs):
        if self.fail:
            raise RuntimeError('Deletion failed')
        self.deleted.append(kwargs)


def obj(key, size, day, version='1'):
    return {'Key': key, 'Size': size, 'VersionId': version,
            'LastModified': datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)}


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.c = {'bucket': 'reolink-video-test', 'prefix': 'camera/',
                  'endpoint': 'https://s3.us-east-005.backblazeb2.com',
                  'limit_bytes': 100, 'target_bytes': 90}

    def test_unchanged_below_limit(self):
        s = FakeS3([{'Versions': [obj('camera/new.mp4', 99, 1)]}])
        self.assertEqual(run(s, self.c, True)['bytes_after_snapshot'], 99)
        self.assertEqual(s.deleted, [])

    def test_paginated_inventory_oldest_first_and_all_versions(self):
        s = FakeS3([{'Versions': [obj('camera/new.mp4', 80, 10)]},
                    {'Versions': [obj('camera/old.mp4', 15, 1),
                                  obj('camera/old.mp4', 15, 2, '2')]}])
        report = run(s, self.c, True)
        self.assertEqual(report['bytes_after_snapshot'], 80)
        self.assertEqual([x['VersionId'] for x in s.deleted], ['1', '2'])
        self.assertTrue(all(x['Bucket'] == self.c['bucket'] for x in s.deleted))

    def test_multiple_cameras_share_capacity_and_global_oldest_first(self):
        s = FakeS3([{'Versions': [obj('camera/front/new.mp4', 45, 10),
                                  obj('camera/back/old.mp4', 20, 1),
                                  obj('camera/garage/middle.mp4', 45, 5)]}])
        report = run(s, self.c, True)
        self.assertEqual(report['bytes_after_snapshot'], 90)
        self.assertEqual([x['Key'] for x in s.deleted], ['camera/back/old.mp4'])

    def test_dry_run_never_deletes(self):
        s = FakeS3([{'Versions': [obj('camera/a.mp4', 110, 1)]}])
        self.assertEqual(run(s, self.c)['versions_selected'], 1)
        self.assertEqual(s.deleted, [])

    def test_photo_bucket_rejected_before_access(self):
        s = FakeS3([])
        with self.assertRaises(ValueError):
            run(s, {**self.c, 'bucket': 'unrelated-photos'}, True)

    def test_partial_bytes_trigger_shared_cleanup(self):
        objects=[obj('camera/old.mp4', 15, 1), obj('camera/new.mp4', 80, 2)]
        selected,total=retention.deletion_plan(objects,self.c,10)
        self.assertEqual(total,90)
        self.assertEqual([x['Key'] for x in selected],['camera/old.mp4'])

    def test_stale_parts_cancelled_but_active_and_dry_run_preserved(self):
        now=datetime.now(timezone.utc)
        class Client:
            aborted=[]
            def get_paginator(self, name):
                class Pages:
                    def paginate(inner, **kw):
                        if name == 'list_multipart_uploads':
                            return [{'Uploads':[{'Key':'camera/e330/old.mp4','UploadId':'old','Initiated':now-timedelta(days=2)},
                                                {'Key':'camera/e330/new.mp4','UploadId':'new','Initiated':now-timedelta(minutes=2)}]}]
                        return [{'Parts':[{'Size':50}]}]
                return Pages()
            def abort_multipart_upload(self, **kw):self.aborted.append(kw['UploadId'])
        c=Client()
        dry=retention.unfinished_inventory(c,self.c,now,False)
        self.assertEqual(dry['unfinished_bytes'],100)
        self.assertEqual(c.aborted,[])
        applied=retention.unfinished_inventory(c,self.c,now,True)
        self.assertEqual(applied['unfinished_bytes'],50)
        self.assertEqual(c.aborted,['old'])

    def test_unexpected_prefix_rejected_before_any_deletion(self):
        s = FakeS3([{'Versions': [obj('photos/a.jpg', 110, 1)]}])
        with self.assertRaises(ValueError):
            run(s, self.c, True)
        self.assertEqual(s.deleted, [])

    def test_failure_does_not_report_success(self):
        s = FakeS3([{'Versions': [obj('camera/a.mp4', 110, 1)]}], fail=True)
        with self.assertRaises(RuntimeError):
            run(s, self.c, True)


if __name__ == '__main__':
    unittest.main()
