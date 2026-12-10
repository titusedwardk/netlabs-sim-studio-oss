from types import SimpleNamespace

from netlabs_sim_studio.api import AdmFormat, AdmStatus, ApplyResult, Change, ChangeSet, Snapshot
from netlabs_sim_studio.batch import BatchRow, BatchRun
from netlabs_sim_studio.gui.tabs import batch_tab


class StubContext:
    def __init__(self):
        self.events = {}
        self.queued = []
        self.messages = []
        self.snap = Snapshot("8925620000000000001", "generic", "00", "now", "test")
    def session(self):
        return SimpleNamespace(info=SimpleNamespace(iccid=self.snap.iccid))
    def snapshot(self):
        return self.snap
    def vault(self):
        return None
    def subscribe(self, event, cb):
        self.events[event] = cb
        return lambda: None
    def notify(self, text, level="info"):
        self.messages.append((text, level))
    def queue(self, changes):
        self.queued.append(changes)


def test_tab_queues_and_waits_for_verified_apply(qapp, monkeypatch):
    ctx = StubContext()
    page = batch_tab.create_page(ctx)
    page.batch = BatchRun([BatchRow(ctx.snap.iccid, imsi="001010000000001")])
    change = Change("MF/ADF.USIM/EF.TEST", "00")
    monkeypatch.setattr("netlabs_sim_studio.batch.build_plan", lambda *a, **kw: ChangeSet("test", [change]))
    page._prepare()
    assert ctx.queued and "1 of 1" in page.heading.text()
    ctx.events["applied"](ApplyResult(True, [change], verified=False))
    assert page.batch.index == 0
    ctx.events["applied"](ApplyResult(True, [change], verified=True))
    assert page.batch.index == 1 and "complete" in page.heading.text()
    assert page.push_button.isEnabled()
    page.close()
    page.deleteLater()


def test_csv_adm_is_only_attempted_after_explicit_confirmation(qapp, monkeypatch):
    ctx = StubContext()
    calls = []
    session = SimpleNamespace(info=SimpleNamespace(iccid=ctx.snap.iccid), adm_status=lambda: AdmStatus(False, None),
                              verify_adm=lambda *args, **kwargs: calls.append((args, kwargs)))
    ctx.session = lambda: session
    def run(fn, on_done=None, on_error=None, busy_text=""):
        result = fn()
        if on_done:
            on_done(result)
    ctx.run = run
    page = batch_tab.create_page(ctx)
    page.batch = BatchRun([BatchRow(ctx.snap.iccid, spn="netLabs", adm1="SYNTHADM", adm_format=AdmFormat.ASCII_UPPER)])
    assert calls == []
    def cancel(parent, title, message, *args):
        assert "SYNTHADM" not in message and "unknown" in message and "ascii-upper" in message
        return batch_tab.QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(batch_tab.QMessageBox, "warning", cancel)
    page._adm()
    assert calls == []
    monkeypatch.setattr(batch_tab.QMessageBox, "warning", lambda *a: batch_tab.QMessageBox.StandardButton.Yes)
    page._adm()
    assert len(calls) == 1 and calls[0][1] == {"confirmed": True}
    page.close()
    page.deleteLater()
