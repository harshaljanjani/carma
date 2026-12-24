import json

from streamlit.testing.v1 import AppTest

from experiments.manifest import ROOT


def test_labels_are_saved_and_the_next_item_appears(tmp_path, monkeypatch):
    out = tmp_path / "labels.json"
    page = AppTest.from_file(str(ROOT / "eval" / "label.py"), default_timeout=30)
    monkeypatch.setenv("CARMA_LABELS", str(out))
    page.run()
    first = page.info[0].value
    page.button[1].click().run()
    assert not page.exception
    assert page.info[0].value != first
    assert [row["verdict"] for row in json.loads(out.read_text())["replies"].values()] == ["unsupported"]
    page.radio[0].set_value("Listings").run()
    page.text_input[0].input("Silver")
    page.button[0].click().run()
    assert json.loads(out.read_text())["listings"]["1"] == {"color": "silver", "mileage_km": None, "price_aed": None}
