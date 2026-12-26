"""One app-owned drawing transfer. No prompt, Tk object, arbitrary job file or idle thread."""
import threading
import time

import downloads


class Transfer:
    def __init__(self):
        self.lock = threading.Lock()
        self.job = self.work = self.cancel = None
        self.serial = 0

    def snapshots(self):
        with self.lock:
            return [self.job.copy()] if self.job else []

    @property
    def active(self):
        return any(j['state'] in downloads.ACTIVE for j in self.snapshots())

    def submit(self, title, work, note, destination=None):
        with self.lock:
            if self.job and self.job['state'] != '已完成':
                raise ValueError('请在下载中心继续或移除上一个绘图任务。')
            self.serial += 1
            self.job = dict(id='art-'+str(self.serial), name='绘图 · '+title, art=True, destination=destination,
                            state='等待中', success=note, note='正在准备', done=0, total=0)
            self.work = work
            self._start()
            return self.job['id']

    def _start(self):
        cancel = self.cancel = threading.Event()
        self.job.update(state='下载中', speed=0, tick=0, note='校验已有文件', done=0, total=0)
        try:
            threading.Thread(target=self._run, args=(self.work,cancel),
                             name='art-transfer',daemon=False).start()
        except RuntimeError:
            self.job.update(state='失败',note='无法创建下载线程，请重试。')
            raise

    def _run(self, work, cancel):
        last = 0
        sample=None
        def report(msg, n=0, total=0):
            nonlocal last,sample
            now=time.monotonic()
            if n and n!=total and now-last<0.12:
                return
            last=now
            with self.lock:
                if (not sample or sample[:2]!=(msg,total) or not total or n<sample[2]):
                    self.job.update(speed=0,tick=0)
                    sample=(msg,total,n,now)
                elif now-sample[3]>=0.65:
                    self.job.update(speed=round((n-sample[2])/(now-sample[3])),tick=now)
                    sample=(msg,total,n,now)
                self.job.update(note=str(msg)[:500],done=n or 0,total=total or 0)
        try:
            work(cancel,report)
        except Exception as exc:
            with self.lock:
                if cancel.is_set():
                    self.job.update(state='已暂停',note='继续时会重新校验并复用已完成的文件。')
                else:
                    self.job.update(state='失败',note=str(exc)[:500] or type(exc).__name__)
        else:
            with self.lock:
                self.job.update(state='已完成',note=self.job['success'])
                self.work=None

    def action(self, ident, op):
        with self.lock:
            j=self.job
            if not j or j['id']!=ident:
                return False
            if op=='pause' and j['state']=='下载中':
                self.cancel.set()
                j['state']='暂停中'
            elif op=='start' and j['state'] in ('已暂停','失败'):
                self._start()
                return True
            elif op=='forget' and j['state'] not in downloads.ACTIVE:
                self.job=self.work=self.cancel=None
        return False

    def close(self):
        with self.lock:
            if self.cancel:
                self.cancel.set()


def watch(app, ident):
    """Called only from the UI thread. A stale callback cannot complete another job."""
    app.nav.schedule()
    def poll():
        if app._closing:
            return
        jobs=app.art_transfer.snapshots()
        if not jobs or jobs[0]['id']!=ident:
            return
        job=jobs[0]
        if job['state'] in downloads.ACTIVE:
            app.after(450,poll)
            return
        app.nav.schedule()
        page=app.content_page
        if hasattr(page,'shelf') and not page.busy:
            page.shelf.loaded=False
            page.refresh()
            page.modules.ready=page.engine_ready
            if not app.manager.closing and page.shelf.tab!='create' and not page.modules.visible:
                page.shelf.scan(job['note'])
            else:
                page.notice(job['note'],job['state']=='失败')
        bad=job['state']=='失败'
        app.toast('绘图任务'+job['state']+' · '+('到下载中心查看原因' if bad else job['note']), 'error' if bad else 'ok')
    app.after(450,poll)
