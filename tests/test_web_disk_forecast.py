from types import SimpleNamespace

from uav_downloader.web import disk_forecast as df

GB = 1e9


class _Notifier:
    def __init__(self):
        self.sent = []

    def notify(self, event, title, detail=''):
        self.sent.append((event, title))


def _make(tmp_path, disk, clock, **kw):
    return df.DiskForecast(tmp_path, tmp_path, usage=lambda _p: SimpleNamespace(**disk),
                           clock=lambda: clock['t'], autostart=False, **kw)


def test_growth_slope_needs_enough_span():
    assert df.growth_per_second([[0, 0], [60, 1]], 60) is None
    pts = [[h * 3600, h * 1e9] for h in range(0, 13)]
    assert abs(df.growth_per_second(pts, 12 * 3600) * 3600 - 1e9) < 1
    assert df.growth_per_second(pts, 12 * 3600 + 2 * df.WINDOW_SECONDS) is None


def test_forecast_alerts_once_then_rearms(tmp_path, monkeypatch):
    monkeypatch.setenv('UAV_DISK_FORECAST_HOURS', '24')
    clock, disk, n = {'t': 0.0}, {'used': 0.0, 'free': 100 * GB}, _Notifier()
    fc = _make(tmp_path, disk, clock, notifier=n)
    for h in range(0, 13):               # +2 GB/h, 100 GB free → ~50 h: no alert
        clock['t'] = h * 3600
        disk['used'] = h * 2 * GB
        r = fc.sample()
    assert r['growth_bytes_per_day'] == round(2 * GB * 24) and 40 < r['full_in_hours'] < 60
    assert n.sent == []
    disk['free'] = 20 * GB                 # 10 h left → alert
    clock['t'] += 3600
    disk['used'] += 2 * GB
    fc.sample()
    assert n.sent == [('disk_warning', 'Disk filling up fast')]
    clock['t'] += 3600
    disk['used'] += 2 * GB
    fc.sample()                            # cooldown: no repeat
    assert len(n.sent) == 1
    # persisted history survives restart
    fc2 = _make(tmp_path, disk, clock)
    assert fc2.estimate()['growth_bytes_per_day'] > 0


def test_shrinking_disk_has_no_eta(tmp_path):
    clock, disk = {'t': 0.0}, {'used': 50 * GB, 'free': 10 * GB}
    fc = _make(tmp_path, disk, clock)
    for h in range(0, 8):
        clock['t'] = h * 3600
        disk['used'] = (50 - h) * GB
        r = fc.sample()
    assert r['growth_bytes_per_day'] < 0 and r['full_in_hours'] is None


def test_no_alert_once_the_disk_stopped_filling(tmp_path):
    """A day of filling, then space is freed: the day's slope still rises, the disk does not."""
    clock, disk, n = {'t': 0.0}, {'used': 0.0, 'free': 500 * GB}, _Notifier()
    fc = _make(tmp_path, disk, clock, notifier=n)
    for h in range(0, 21):
        clock['t'], disk['used'] = h * 3600, h * 4 * GB
        fc.sample()
    disk['free'] = 20 * GB
    for h in range(21, 25):
        clock['t'], disk['used'] = h * 3600, disk['used'] - GB
        n.sent.clear()
        r = fc.sample()
    assert r['full_in_hours'] is None and n.sent == []


def test_restart_does_not_repeat_the_alert(tmp_path):
    class _History:
        def __init__(self):
            self.rows = []

        def list(self, *, limit=300):
            return self.rows[::-1]

        def record(self, kind, status, name, *, detail=''):
            self.rows.append({'ts': clock['t'], 'kind': kind, 'name': name})

    clock, disk, n, hist = {'t': 0.0}, {'used': 0.0, 'free': 20 * GB}, _Notifier(), _History()
    fc = _make(tmp_path, disk, clock, notifier=n, history=hist)
    for h in range(1, 9):
        clock['t'], disk['used'] = h * 3600, h * 2 * GB
        fc.sample()
    assert len(n.sent) == 1
    for hours, alerts in ((1, 1), (6, 2)):      # soon after a restart: quiet; 6 h later: again
        clock['t'] += hours * 3600
        disk['used'] += hours * 2 * GB
        fc = _make(tmp_path, disk, clock, notifier=n, history=hist)
        fc.sample()
        assert len(n.sent) == alerts
