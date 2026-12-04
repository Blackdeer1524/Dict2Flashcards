"""Plugin settings migration preserves values and the complete plugin hierarchy."""
import json

import pytest

from src.plugins_management import config_management as configs


@pytest.fixture
def locations(tmp_path, monkeypatch):
    plugins = tmp_path / "src" / "plugins"
    central = tmp_path / "configurations" / "plugins"
    monkeypatch.setattr(configs, "PLUGINS_DIR", plugins)
    monkeypatch.setattr(configs, "PLUGIN_CONFIGS_DIR", central)
    return plugins, central


def load(location, **kwargs):
    return configs.LoadableConfig({"timeout": (1, [int], [])}, "docs", str(location), **kwargs)


def test_plugin_settings_are_moved_without_changing_original_values(locations):
    plugins, central = locations
    directory = plugins / "parsers/audio/web/forvo"
    directory.mkdir(parents=True)
    original = directory / "config.json"
    original.write_text('{ "timeout": 17 }\n')
    config = load(directory)
    target = central / "parsers/audio/web/forvo/config.json"
    assert config["timeout"] == 17
    assert target.read_text() == '{ "timeout": 17 }\n'
    assert not original.exists()
    config["timeout"] = 9
    config.save()
    assert json.loads(target.read_text()) == {"timeout": 9}
    assert load(directory)["timeout"] == 9
    assert not original.exists()


def test_same_named_plugins_in_different_categories_have_separate_settings(locations):
    plugins, central = locations
    for path, value in [("parsers/word/web/cambridge", 2),
                        ("parsers/word/local/cambridge", 3),
                        ("parsers/audio/local/cambridge", 4),
                        ("saving/format_processors/csv", 5)]:
        config = load(plugins / path)
        config["timeout"] = value
        config.save()
    for path, value in [("parsers/word/web/cambridge", 2),
                        ("parsers/word/local/cambridge", 3),
                        ("parsers/audio/local/cambridge", 4),
                        ("saving/format_processors/csv", 5)]:
        assert load(plugins / path)["timeout"] == value
        assert (central / path / "config.json").is_file()
        assert not (plugins / path).exists()


def test_existing_central_settings_win_and_conflicts_are_backed_up(locations):
    plugins, central = locations
    directory = plugins / "parsers/image/google"
    directory.mkdir(parents=True)
    old = directory / "config.json"
    old.write_text('{"timeout": 2}')
    target = central / "parsers/image/google/config.json"
    target.parent.mkdir(parents=True)
    target.write_text('{"timeout": 10}')
    backup = target.with_name("config.legacy.json")
    backup.write_text('{"timeout": 3}')
    assert load(directory)["timeout"] == 10
    assert backup.read_text() == '{"timeout": 3}'
    assert target.with_name("config.legacy-1.json").read_text() == '{"timeout": 2}'
    assert not old.exists()
    assert load(directory)["timeout"] == 10
    assert len(list(target.parent.glob("config.legacy*.json"))) == 2


def test_identical_legacy_settings_are_removed_without_extra_backup(locations):
    plugins, central = locations
    directory = plugins / "parsers/sentence/llm_prompt"
    directory.mkdir(parents=True)
    (directory / "config.json").write_text('{"timeout": 7}')
    target = central / "parsers/sentence/llm_prompt/config.json"
    target.parent.mkdir(parents=True)
    target.write_text('{"timeout": 7}')
    assert load(directory)["timeout"] == 7
    assert not (directory / "config.json").exists()
    assert not list(target.parent.glob("*.legacy*.json"))


def test_non_plugin_config_paths_and_custom_filenames_are_preserved(locations, tmp_path):
    plugins, central = locations
    for directory, name in [(tmp_path / "configurations", "config.json"),
                             (tmp_path / "configurations/chaining_data", "chain.json"),
                             (tmp_path / "plugins-extra/provider", "config.json")]:
        config = load(directory, _config_file_name=name)
        assert config._conf_file_path == str(directory / name)
        assert (directory / name).is_file()
    config = load(plugins / "parsers/image/google", _config_file_name="custom.json")
    assert config._conf_file_path == str(central / "parsers/image/google/custom.json")
