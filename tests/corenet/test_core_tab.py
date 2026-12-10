from netlabs_sim_studio.api import CardSecrets, FileValue, Snapshot
from netlabs_sim_studio.gui.tabs import core_tab
from netlabs_sim_studio import codecs


class StubVault:
    enabled = True
    unlocked = True
    def get(self, iccid):
        return CardSecrets(iccid, ki="00" * 16, opc="11" * 16)


class StubContext:
    def __init__(self):
        self.v = StubVault()
        self.messages = []
        self.snap = Snapshot("8925620000000000001", "generic", "00", "now", "test", {
            "MF/ADF.USIM/EF.IMSI": FileValue("MF/ADF.USIM/EF.IMSI", raw=codecs.encode_imsi("001010000000001")),
            "MF/DF.TELECOM/EF.MSISDN": FileValue("MF/DF.TELECOM/EF.MSISDN", records=[codecs.encode_msisdn("100001")])})
    def snapshot(self):
        return self.snap
    def vault(self):
        return self.v
    def notify(self, text, level="info"):
        self.messages.append((text, level))
    def subscribe(self, event, cb):
        return lambda: None
    def run(self, fn, on_done=None, on_error=None, busy_text=""):
        try:
            result = fn()
            if on_done:
                on_done(result)
        except Exception as error:
            if on_error:
                on_error(error)


def test_prefill_preview_and_confirmation(qapp, monkeypatch):
    ctx = StubContext()
    page = core_tab.create_page(ctx)
    assert core_tab.ORDER == 85 and page.edits["imsi"].text() == "001010000000001"
    monkeypatch.setattr(core_tab, "read_existing", lambda *a, **kw: None)
    page.dry_run.setChecked(False)
    page._preview()
    assert "00" * 16 not in page.output.toPlainText()
    assert "11" * 16 not in page.output.toPlainText()
    calls = []
    monkeypatch.setattr(core_tab, "push", lambda *a, **kw: calls.append(kw))
    def cancel(parent, title, message, *args):
        assert "This writes to the live core." in message and "001010000000001" in message and "lab" in message
        return core_tab.QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(core_tab.QMessageBox, "warning", cancel)
    page._push()
    assert calls == []
    page.edits["msisdn"].setText("100002")
    assert not page.push_button.isEnabled() and not page.output.toPlainText()
    page._push()
    assert "Preview" in ctx.messages[-1][0]
    page.close()
    page.deleteLater()


def test_vault_lock_drops_prefilled_keys(qapp):
    ctx = StubContext()
    page = core_tab.create_page(ctx)
    ctx.v.unlocked = False
    page._vault_poll()
    assert page.edits["k"].text() == page.edits["opc"].text() == ""
    page.close()
    page.deleteLater()


def test_editing_one_key_does_not_keep_other_vault_key_after_lock(qapp):
    ctx = StubContext()
    page = core_tab.create_page(ctx)
    page.edits["k"].setText("22" * 16)
    page._manual_keys("k")
    ctx.v.unlocked = False
    page._vault_poll()
    assert page.edits["k"].text() == "22" * 16
    assert page.edits["opc"].text() == ""
    page.close()
    page.deleteLater()
