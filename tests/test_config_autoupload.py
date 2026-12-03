import json

from collector.config import Config


def test_sending_is_on_for_a_new_install(tmp_path):
    assert Config(tmp_path)["autoUpload"] is True


def test_an_older_config_that_never_had_the_change_turns_sending_on_once(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"autoUpload": False, "install": "x"}), encoding="utf-8")
    assert Config(tmp_path)["autoUpload"] is True


def test_turning_it_off_after_the_change_sticks(tmp_path):
    c = Config(tmp_path)
    c.update(autoUpload=False)
    assert Config(tmp_path)["autoUpload"] is False


def test_no_release_yet_reads_as_up_to_date(tmp_path):
    import io
    import urllib.error

    from collector import selfupdate

    def get(url, limit):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))

    c = Config(tmp_path)
    assert selfupdate.check(c, force=True, get=get)["state"] == "current"
