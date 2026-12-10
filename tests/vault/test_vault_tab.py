from netlabs_sim_studio.api import CardSecrets
from netlabs_sim_studio.gui.tabs.vault_tab import ORDER, TITLE, create_page


class StubVault:
    enabled = True
    unlocked = True
    def __init__(self):
        self.entries = {"8925620000000000001": CardSecrets("8925620000000000001", ki="00" * 16, adm1="SYNTHADM")}
    def list(self):
        return list(self.entries)
    def get(self, iccid):
        return self.entries.get(iccid)
    def lock(self):
        self.unlocked = False
    def unlock(self, passphrase):
        self.unlocked = passphrase == "synthetic"
    def set_enabled(self, on, passphrase=None, *, wipe=False):
        self.enabled = on
        self.unlocked = on


class StubContext:
    def __init__(self):
        self.v = StubVault()
        self.messages = []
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


def test_vault_page_masks_and_lock_clears(qapp):
    ctx = StubContext()
    page = create_page(ctx)
    assert (TITLE, ORDER) == ("Vault", 80)
    assert page.table.rowCount() == 1
    assert page.table.item(0, 2).text() == "**"
    assert page.table.item(0, 4).text() == "**"
    page._lock()
    assert page.table.rowCount() == 0
    assert page.status.text() == "On · locked"
    page.close()
    page.deleteLater()


def test_reveal_requires_reauthentication(qapp, monkeypatch):
    ctx = StubContext()
    page = create_page(ctx)
    page.table.setCurrentCell(0, 0)
    calls = []
    monkeypatch.setattr(page, "_passphrase", lambda *a, **k: None)
    monkeypatch.setattr(page, "_reveal", lambda iccid: calls.append(iccid))
    page._show()
    assert calls == []
    monkeypatch.setattr(page, "_passphrase", lambda *a, **k: "synthetic")
    page._show()
    assert calls == ["8925620000000000001"]
    page.close()
    page.deleteLater()
