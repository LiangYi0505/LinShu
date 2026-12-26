"""Offline regression checks for Beta 50's shared task center."""
import threading
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock

import downloads
import task_center as tasks


class TaskCenterTests(unittest.TestCase):
    def test_stable_grouping(self):
        jobs = [dict(id=i, state=s) for i, s in enumerate(
            ('已完成', '已暂停', '下载中', '处理中', downloads.READY))]
        self.assertEqual([j['id'] for j in tasks.ordered(jobs)], [2, 3, 1, 4, 0])
        self.assertEqual(tasks.ordered(jobs, '待处理'), [jobs[1], jobs[4]])
        self.assertEqual(tasks.summary(jobs)[0], '2 项正在进行')

    def test_install_is_counted_once(self):
        page = NS(app=NS(), busy=True, screen='tools', progress=('配置', 1, 2),
                  task_label='安装', installing_id='a', cancel=threading.Event())
        jobs = [dict(id='a', state=downloads.READY), dict(id='b', state='已暂停')]
        self.assertEqual([j['id'] for j in tasks.rows(page, jobs)], ['current', 'b'])
        page.cancel.set()
        self.assertEqual(tasks.rows(page, jobs)[0]['state'], '取消中')
        page.busy = False
        self.assertEqual(tasks.rows(page, jobs), jobs)

    def test_pause_commit_before_signaling(self):
        event = threading.Event()
        jobs = [dict(id='a', state='下载中'), dict(id='b', state='等待中')]
        queue = NS(jobs=jobs, lock=threading.Lock(), running={'a': event},
                   save=Mock(side_effect=OSError), pump=Mock())
        with self.assertRaises(OSError):
            downloads.Queue.batch(queue, ['a', 'b'], 'pause')
        self.assertFalse(event.is_set())
        queue.pump.assert_not_called()
        self.assertEqual([j['state'] for j in jobs], ['下载中', '等待中'])
        queue.save.side_effect = None
        downloads.Queue.batch(queue, ['a', 'b'], 'pause')
        self.assertTrue(event.is_set())
        self.assertEqual([j['state'] for j in jobs], ['暂停中', '已暂停'])


if __name__ == '__main__':
    unittest.main()
