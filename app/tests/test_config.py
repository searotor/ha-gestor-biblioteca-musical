"""What Home Assistant is asked for must stay at the minimum."""

import re
from pathlib import Path

import pytest
import yaml

from mlm import PROJECT, VERSION, settings
from mlm.web import PORT

APP = Path(__file__).parents[1]
CONFIG = yaml.safe_load((APP / "config.yaml").read_text())
ALLOWED = {
    "name", "version", "slug", "stage", "description", "arch", "init", "startup", "boot", "ingress", "ingress_port",
    "ingress_stream", "panel_icon", "panel_title", "panel_admin", "map", "options", "schema", "backup_exclude",
}


def test_nothing_else_is_requested():
    """No ports, host network, privileges, API access or other folders."""
    assert set(CONFIG) <= ALLOWED | {"url"}
    assert CONFIG.get("url", "") == PROJECT
    assert CONFIG["map"] == [{"type": "media", "read_only": False}]


def test_ingress():
    assert CONFIG["ingress"] and CONFIG["ingress_stream"] and CONFIG["panel_admin"] is False
    assert CONFIG["ingress_port"] == PORT and CONFIG["version"] == VERSION


def test_options_are_explained():
    texts = yaml.safe_load((APP / "translations" / "es.yaml").read_text())["configuration"]
    assert set(texts) == set(CONFIG["options"]) == set(CONFIG["schema"])


def test_versions_are_pinned():
    lines = [x for x in (APP / "requirements.txt").read_text().splitlines() if x and not x.startswith("#")]
    assert len(lines) > 4 and all("==" in line for line in lines)
    # What is installed is the same, and each package with its digest.
    lock = re.findall(r"^(\S+==\S+) \\\n    --hash=sha256:[0-9a-f]{64}$", (APP / "requirements.lock").read_text(), re.M)
    assert lock == lines and "--require-hashes" in (APP / "Dockerfile").read_text()
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64}$", (APP / "Dockerfile").read_text(), re.M)


def load(tmp_path, **changes):
    import json
    path = tmp_path / "options.json"
    path.write_text(json.dumps({**CONFIG["options"], **changes}))
    return settings.load(path)


def test_default_options(tmp_path):
    s = load(tmp_path)
    assert str(s.library_path) == "/media/musica" and s.threshold == 0.9 and s.max_unpacked == 2 * s.max_upload


@pytest.mark.parametrize("path", ["/media", "/media/", "/config", "/", "/media/../config", "media/x", "/share/x"])
def test_the_library_is_always_inside_media(tmp_path, path):
    with pytest.raises(ValueError):
        load(tmp_path, library_path=path)


@pytest.mark.parametrize("path", ["/config/x", "/media", "/media/musica", "/media/musica/copias", "/media/../x"])
def test_the_copies_go_to_another_folder_of_media(tmp_path, path):
    with pytest.raises(ValueError):
        load(tmp_path, backup_path=path)
    assert load(tmp_path).backup_path is None and str(load(tmp_path, backup_path="/media/copias").backup_path) == "/media/copias"


def test_it_is_said_to_be_experimental():
    assert CONFIG["stage"] == "experimental"


@pytest.mark.parametrize("url", ["ftp://x", "http://a:b@x", "nada"])
def test_wrong_address_of_music_assistant(tmp_path, url):
    with pytest.raises(ValueError):
        load(tmp_path, music_assistant_url=url)


def test_the_changes_of_this_version_are_written():
    """Home Assistant shows that file. It goes in the image and in the code that is handed over."""
    from mlm import VERSION
    from mlm.web import SOURCE
    text = (APP / "CHANGELOG.md").read_text()
    assert text.index("## ") == text.index(f"## {VERSION} (") and all(f"## 0.1.0.dev{n} (" in text for n in range(1, 7))
    assert "CHANGELOG.md" in SOURCE and "!CHANGELOG.md" in (APP / ".dockerignore").read_text().split()


def test_what_an_old_version_left_in_the_options(tmp_path):
    """The notices of 0.1.0.dev9 are gone. Their options may still come, and nothing is done with them."""
    s = load(tmp_path, notify_url="http://x", notify_key="a1B2" * 8, notify_people=[{"name": "x", "key": "y"}])
    assert s == load(tmp_path) and not any("notify" in k for k in [*CONFIG["options"], *CONFIG["schema"]])


def test_no_permissions_over_home_assistant():
    assert not {"homeassistant_api", "hassio_api", "hassio_role", "auth_api", "ports", "host_network", "full_access", "privileged", "docker_api"} & set(CONFIG)
